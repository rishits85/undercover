"""The UnderCover backend API: the only place the agent calls the backend."""

import os
from typing import Any

import httpx

DEFAULT_URL = "http://127.0.0.1:8000"


Unreachable = httpx.TransportError
"""The backend couldn't be reached, as before it has started."""


class BackendError(Exception):
    """The backend refused a request."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"{status}: {detail}")
        self.status = status


def client() -> httpx.Client:
    """Return a client for the backend at UNDERCOVER_API; the tests replace this."""
    base_url = os.getenv("UNDERCOVER_API", DEFAULT_URL)
    return httpx.Client(base_url=base_url, timeout=30)


def call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Send one request and return its JSON, raising BackendError if refused."""
    with client() as http:
        response = http.request(method, f"/api{path}", json=body)
    if response.is_error:
        raise BackendError(response.status_code, str(response.json()["detail"]))
    return response.json()


def list_claims() -> list[dict[str, Any]]:
    return call("GET", "/claims")


def get_claim(claim_id: str) -> dict[str, Any]:
    return call("GET", f"/claims/{claim_id}")


def get_policy(policy_id: str) -> dict[str, Any]:
    return call("GET", f"/policies/{policy_id}")


def get_claim_history(customer_id: str) -> list[dict[str, Any]]:
    return call("GET", f"/customers/{customer_id}/claims")


def get_configuration() -> dict[str, Any]:
    """The current version of the claim agent's configuration, with no scores."""
    return call("GET", "/configuration")


def get_configuration_version(version: int) -> dict[str, Any]:
    """One version of the claim agent's configuration, with no scores."""
    return call("GET", f"/configuration/versions/{version}")


def list_sections(document: str) -> list[dict[str, Any]]:
    return call("GET", f"/documents/{document}/sections")


def get_section(claim_id: str, document: str, number: int) -> dict[str, Any]:
    return call("GET", f"/claims/{claim_id}/documents/{document}/sections/{number}")


def start_claim(claim_id: str, thread_id: str) -> dict[str, Any]:
    return call("POST", f"/claims/{claim_id}/start", {"thread_id": thread_id})


def fail_claim(claim_id: str, error: str, counts: bool) -> dict[str, Any]:
    body = {"error": error, "counts": counts}
    return call("POST", f"/claims/{claim_id}/failure", body)


def record_step(claim_id: str, kind: str, content: str) -> dict[str, Any]:
    body = {"kind": kind, "content": content}
    return call("POST", f"/claims/{claim_id}/steps", body)


def record_decision(
    claim_id: str, decision: str, payout: float, section: str, reason: str
) -> dict[str, Any]:
    body = {
        "decision": decision,
        "payout": payout,
        "section": section,
        "reason": reason,
    }
    return call("POST", f"/claims/{claim_id}/decision", body)


def calculate_payout(
    claim_id: str, benefit: str, lines: list[dict[str, Any]], paid_by_others: float
) -> dict[str, Any]:
    body = {"benefit": benefit, "lines": lines, "paid_by_others": paid_by_others}
    return call("POST", f"/claims/{claim_id}/payout", body)


def record_model_call(claim_id: str, model_call: dict[str, Any]) -> dict[str, Any]:
    """Record one model call: run_id, model, input_tokens, output_tokens and cost."""
    return call("POST", f"/claims/{claim_id}/model-calls", model_call)


def start_work(claim_id: str, run_id: int, agent: int) -> dict[str, Any]:
    body = {"run_id": run_id, "agent": agent}
    return call("POST", f"/claims/{claim_id}/work", body)


def finish_work(work_id: int) -> dict[str, Any]:
    return call("POST", f"/work/{work_id}/finish")


def pay_claim(claim_id: str, amount: float) -> dict[str, Any]:
    return call("POST", f"/claims/{claim_id}/payment", {"amount": amount})


def create_dispatch(
    version: int, concurrency: int, settings: tuple[str, str]
) -> dict[str, Any]:
    model, reasoning_effort = settings
    body = {
        "version": version,
        "concurrency": concurrency,
        "model": model,
        "reasoning_effort": reasoning_effort,
    }
    return call("POST", "/dispatches", body)


def create_evaluation(
    labelled_set: str,
    tiny: bool,
    concurrency: int,
    version_and_round: tuple[int, int],
    settings: tuple[str, str],
) -> dict[str, Any]:
    """Create an evaluation: the version it works and its round, or round 0."""
    version, round_id = version_and_round
    model, reasoning_effort = settings
    body = {
        "version": version,
        "round_id": round_id,
        "labelled_set": labelled_set,
        "tiny": tiny,
        "concurrency": concurrency,
        "model": model,
        "reasoning_effort": reasoning_effort,
    }
    return call("POST", "/evaluations", body)


def get_run(run_id: int) -> dict[str, Any]:
    return call("GET", f"/runs/{run_id}")


def add_run_claims(run_id: int, claim_ids: list[str]) -> dict[str, Any]:
    return call("PUT", f"/runs/{run_id}/claims", {"claim_ids": claim_ids})


def finish_run(run_id: int, status: str) -> dict[str, Any]:
    return call("POST", f"/runs/{run_id}/finish", {"status": status})


def stop_unfinished_runs() -> list[dict[str, Any]]:
    return call("POST", "/runs/stop-unfinished")
