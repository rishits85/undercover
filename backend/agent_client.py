"""The backend's only way to reach the agent service, at UNDERCOVER_AGENT."""

import logging
import os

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


def start_run(path: str, body: dict[str, object]) -> None:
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
