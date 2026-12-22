"""The backend's only way to reach the agent service, at UNDERCOVER_AGENT."""

import logging
import os

import httpx

DEFAULT_URL = "http://127.0.0.1:8002"

log = logging.getLogger("uvicorn.error")


def client() -> httpx.Client:
    """Return a client for the agent service; the tests replace this."""
    return httpx.Client(base_url=os.getenv("UNDERCOVER_AGENT", DEFAULT_URL), timeout=10)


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
