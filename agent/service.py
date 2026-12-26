"""The agent's web service: its entry point beside `uv run -m agent`.

The backend calls it to start a dispatch, and to pick a claim back up once a
handler's sign-off is saved. It answers at once and does the work in the
background, so the backend never waits. Only one dispatch or evaluation runs at
a time. When it starts, it marks any dispatch or evaluation still running as
stopped, since a restart ended it. `npm run dev` starts it on port 8002, the
address the backend has in UNDERCOVER_AGENT. In the cloud the agent runs as a
service like this, apart from the app.
"""

import logging
import threading
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field

from agent import api, checkpoints, claims, dispatcher, harness, tracing

ClaimId = Annotated[str, Path(pattern=r"^CLM-\d+$", max_length=20)]
BACKEND_WAIT_SECONDS = 60
ALREADY_RUNNING = "A dispatch or evaluation is already running"

log = logging.getLogger("uvicorn.error")


class StartDispatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    concurrency: int = Field(ge=1, le=25, description="Claim agents at once")


class StartEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    labelled_set: Literal["evaluation", "held_out"]
    tiny: bool = Field(description="Just the set's five tiny claims")
    concurrency: int = Field(ge=1, le=25, description="Claim agents at once")


class OneRun:
    """Held while a dispatch or evaluation runs, so only one runs at a time."""

    lock = threading.Lock()


def stop_unfinished_runs() -> None:
    """Mark runs a restart ended as stopped, waiting for the backend to start."""
    for _ in range(BACKEND_WAIT_SECONDS):
        try:
            stopped = api.stop_unfinished_runs()
        except api.Unreachable:
            time.sleep(1)
            continue
        for run in stopped:
            log.info("Marked %s %s as stopped", run["kind"], run["run_id"])
        return
    log.warning("The backend didn't answer, so no run was marked as stopped")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    """Open the saver once, and mark the runs a restart ended as stopped."""
    with checkpoints.open_saver():
        threading.Thread(target=stop_unfinished_runs, daemon=True).start()
        yield


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)
router = APIRouter(prefix="/api")


def carry_on(claim_id: str) -> None:
    """Carry on a claim with unfinished work, and send its trace to Langfuse.

    It goes through harness.run_claim, so a claim a dispatch is already working
    isn't worked twice at once.
    """
    try:
        if claims.is_unfinished(api.get_claim(claim_id)):
            harness.run_claim(claim_id)
    finally:
        tracing.flush_traces()


def run_alone(work: Callable[[], object]) -> None:
    """Do a run's work holding the one-run lock, then let it go."""
    try:
        work()
    finally:
        OneRun.lock.release()
        tracing.flush_traces()


def start_alone(background_tasks: BackgroundTasks, work: Callable[[], object]) -> None:
    """Start a run in the background, or refuse with a 409 while one is running."""
    if not OneRun.lock.acquire(blocking=False):
        raise HTTPException(409, ALREADY_RUNNING)
    background_tasks.add_task(run_alone, work)


@router.get("/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the agent service is running."""
    return {"status": "ok"}


@router.post("/claims/{claim_id}/resume", operation_id="resume_claim", status_code=202)
def resume_claim(
    claim_id: ClaimId, background_tasks: BackgroundTasks
) -> dict[str, str]:
    """Pick a claim back up from where it stopped, such as after a sign-off."""
    background_tasks.add_task(carry_on, claim_id)
    return {"status": "accepted"}


@router.post("/dispatches", operation_id="start_dispatch", status_code=202)
def start_dispatch(
    request: StartDispatchRequest, background_tasks: BackgroundTasks
) -> dict[str, str]:
    """Start a dispatch of the queue with up to N claim agents at once."""
    start_alone(background_tasks, lambda: dispatcher.run_dispatch(request.concurrency))
    return {"status": "accepted"}


@router.post("/evaluations", operation_id="start_evaluation", status_code=202)
def start_evaluation(
    request: StartEvaluationRequest, background_tasks: BackgroundTasks
) -> dict[str, str]:
    """Start an evaluation on a labelled set with up to N claim agents at once."""
    start_alone(
        background_tasks,
        lambda: dispatcher.run_evaluation(
            request.labelled_set, request.tiny, request.concurrency
        ),
    )
    return {"status": "accepted"}


app.include_router(router)
