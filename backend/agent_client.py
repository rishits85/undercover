"""The backend's only way to reach the agent service, at UNDERCOVER_AGENT."""

import logging
import os
from collections.abc import Mapping

import httpx

DEFAULT_URL = "http://127.0.0.1:8002"

log = logging.getLogger("uvicorn.error")


def client() -> httpx.Client:
    """Return a client for the agent service; the tests replace this."""
    return httpx.Client(base_url=os.getenv("UNDERCOVER_AGENT", DEFAULT_URL), timeout=10)


class Unavailable(Exception):
    """The agent service can't be reached."""


class Refused(Exception):
    """The agent service refused to start a run."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status


def start_run(path: str, body: Mapping[str, object]) -> None:
    """Ask the agent service to start a run, raising if it can't or won't."""
    try:
        with client() as http:
            response = http.post(path, json=body)
    except httpx.HTTPError as error:
        raise Unavailable from error
    if response.is_error:
        raise Refused(response.status_code, str(response.json().get("detail")))


def start_dispatch(concurrency: int) -> None:
    """Ask the agent service to start a dispatch with N claim agents at once."""
    start_run("/api/dispatches", {"concurrency": concurrency})


def start_evaluation(labelled_set: str, tiny: bool, concurrency: int) -> None:
    """Ask the agent service to start an evaluation on a labelled set."""
    body = {"labelled_set": labelled_set, "tiny": tiny, "concurrency": concurrency}
    start_run("/api/evaluations", body)


def start_round(started_by: str) -> None:
    """Ask the agent service to start a round of the improver."""
    start_run("/api/rounds", {"started_by": started_by})


def decide_proposal(
    proposal_id: int, decision: str, message: str, handler: str
) -> None:
    """Pass a handler's decision on one of the improver's proposals to the service."""
    body = {"decision": decision, "message": message, "handler": handler}
    start_run(f"/api/proposals/{proposal_id}/decision", body)


def stop_round(round_id: int) -> None:
    """Tell the agent a round was stopped, so it drops a paused round's work.

    The stop is already saved, and the backend refuses anything the round records,
    so when the agent can't be reached the stop still stands.
    """
    try:
        with client() as http:
            http.post(f"/api/rounds/{round_id}/stop").raise_for_status()
    except httpx.HTTPError as error:
        log.warning("Couldn't tell the agent round %s stopped: %s", round_id, error)


def resume_claim(claim_id: str) -> None:
    """Ask the agent to pick a signed-off claim back up.

    The sign-off is already saved, so when the agent can't be reached it stands,
    and the agent picks the claim up the next time it runs.
    """
    try:
        with client() as http:
            http.post(f"/api/claims/{claim_id}/resume").raise_for_status()
    except httpx.HTTPError as error:
        log.warning("Couldn't reach the agent to pick up %s: %s", claim_id, error)
