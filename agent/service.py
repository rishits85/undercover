"""The agent's web service: its entry point beside `uv run -m agent`.

The backend calls resume_claim once a handler's sign-off is saved, and the
service carries the claim on from where its graph stopped, in the background,
so the backend never waits for the payment. `npm run dev` starts it on port
8002, the address the backend has in UNDERCOVER_AGENT. In the cloud the agent
runs as a service like this, apart from the app.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, FastAPI, Path

from agent import api, checkpoints, claims, harness, tracing

ClaimId = Annotated[str, Path(pattern=r"^CLM-\d+$", max_length=20)]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    """Open the saver once, for every claim the service carries on."""
    with checkpoints.open_saver():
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


app.include_router(router)
