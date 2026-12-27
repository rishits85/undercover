"""The agent's web service: its entry point beside `uv run -m agent`.

The backend calls it to start a dispatch, an evaluation or a round of the
improver, to pass on a handler's decision on the improver's proposal, and to pick
a claim back up once a handler's sign-off is saved. It answers at once and does
the work in the background, so the backend never waits. Only one dispatch,
evaluation or stretch of a round's work runs at a time, and a refusal says what
is running; the improver's own evaluations are part of its stretch. When it
starts, it marks any dispatch, evaluation or round at work as stopped, since a
restart ended it. `npm run dev` starts it on port 8002, the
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

from agent import (
    api,
    checkpoints,
    claims,
    dispatcher,
    harness,
    improver,
    improver_api,
    tracing,
)

ClaimId = Annotated[str, Path(pattern=r"^CLM-\d+$", max_length=20)]
RoundId = Annotated[int, Path(ge=1)]
ProposalId = Annotated[int, Path(ge=1)]
BACKEND_WAIT_SECONDS = 60

log = logging.getLogger("uvicorn.error")


class StartDispatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    concurrency: int = Field(ge=1, le=25, description="Claim agents at once")


class StartEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    labelled_set: Literal["evaluation", "held_out"]
    tiny: bool = Field(description="Just the set's five tiny claims")
    concurrency: int = Field(ge=1, le=25, description="Claim agents at once")


class StartRoundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    started_by: str = Field(min_length=1, max_length=200)


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    message: str = Field(max_length=4000)
    handler: str = Field(min_length=1, max_length=200)


class OneRun:
    """Held while a dispatch, an evaluation or a stretch of a round's work runs, so
    only one runs at a time, with what holds it, for a refusal to name."""

    lock = threading.Lock()
    holder = ""


def stop_unfinished_runs() -> None:
    """Mark the runs and rounds a restart ended as stopped, once the backend is up.

    A round waiting for a handler isn't stopped: it resumes when they decide.
    """
    for _ in range(BACKEND_WAIT_SECONDS):
        try:
            stopped = api.stop_unfinished_runs()
            rounds = improver_api.stop_working_rounds()
        except api.Unreachable:
            time.sleep(1)
            continue
        for run in stopped:
            log.info("Marked %s %s as stopped", run["kind"], run["run_id"])
        for round_ in rounds:
            log.info("Marked round %s as stopped", round_["round_id"])
        return
    log.warning("The backend didn't answer, so no run was marked as stopped")


@asynccontextmanager
async def lifespan(started: FastAPI) -> AsyncGenerator[None]:
    """Open the saver once, and mark the runs a restart ended as stopped.

    The marking waits for the backend in a thread of its own, kept on the app's
    state, so the service starts without waiting.
    """
    with checkpoints.open_saver():
        started.state.marking = threading.Thread(
            target=stop_unfinished_runs, daemon=True
        )
        started.state.marking.start()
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
        OneRun.holder = ""
        OneRun.lock.release()
        tracing.flush_traces()


def start_alone(
    background_tasks: BackgroundTasks, work: Callable[[], object], holder: str
) -> None:
    """Start work in the background, or refuse with a 409 saying what is running."""
    if not OneRun.lock.acquire(blocking=False):
        raise HTTPException(409, f"{OneRun.holder} is running")
    OneRun.holder = holder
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
    start_alone(
        background_tasks,
        lambda: dispatcher.run_dispatch(request.concurrency),
        "A dispatch",
    )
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
        "An evaluation",
    )
    return {"status": "accepted"}


@router.post("/rounds", operation_id="start_round", status_code=202)
def start_round(
    request: StartRoundRequest, background_tasks: BackgroundTasks
) -> dict[str, str]:
    """Start a round of the improver, up to its first pause for a handler."""
    start_alone(
        background_tasks, lambda: improver.run_round(request.started_by), "A round"
    )
    return {"status": "accepted"}


@router.post(
    "/proposals/{proposal_id}/decision", operation_id="decide_proposal", status_code=202
)
def decide_proposal(
    proposal_id: ProposalId,
    request: DecisionRequest,
    background_tasks: BackgroundTasks,
) -> dict[str, str]:
    """Record a handler's decision on a proposal and carry the improver on."""
    start_alone(
        background_tasks,
        lambda: improver.resume_round(
            proposal_id, request.decision, request.message, request.handler
        ),
        "A round",
    )
    return {"status": "accepted"}


@router.post("/rounds/{round_id}/stop", operation_id="stop_round", status_code=202)
def stop_round(round_id: RoundId, background_tasks: BackgroundTasks) -> dict[str, str]:
    """Drop a stopped round's saved work. The backend already refuses the rest."""
    background_tasks.add_task(improver.drop_round, round_id)
    return {"status": "accepted"}


app.include_router(router)
