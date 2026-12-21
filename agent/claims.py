"""UnderCover's rules for a run of the queue, which the harness and tools apply."""

from typing import Any

from agent import api

IN_QUEUE = ("waiting", "failed")
NOT_FOUND = 404


def claims_in_queue() -> list[dict[str, Any]]:
    """Return the claims a run may work: waiting ones and failed ones to retry."""
    return [c for c in api.list_claims() if c["status"] in IN_QUEUE]


def unfinished(started: list[str], cap: int) -> str | None:
    """Say why a run can't finish yet, or None when no claim was missed."""
    queue = claims_in_queue()
    owed = [
        c["claim_id"]
        for c in queue
        if c["claim_id"] in started and c["status"] == "failed"
    ]
    if owed:
        return f"Not finished: {', '.join(owed)} failed and must be tried again."
    missed = [c["claim_id"] for c in queue if c["claim_id"] not in started]
    if missed and (not cap or len(started) < cap):
        return (
            f"Not finished: {len(missed)} claims are still waiting inside the cap,"
            f" such as {', '.join(missed[:5])}. Work them first."
        )
    return None


def is_undecided(claim: dict[str, Any]) -> bool:
    """Say whether a claim is being worked and has no decision yet."""
    return claim["status"] == "in_progress" and claim["decision"] is None


def is_unfinished(claim: dict[str, Any]) -> bool:
    """Say whether a claim was stopped partway, signed off, or approved and unpaid."""
    decision = claim["decision"]
    if claim["status"] == "in_progress":
        return True
    return (
        claim["status"] == "decided"
        and decision is not None
        and decision["decision"] == "approve"
        and claim["payment"] is None
        and decision["payout"] > claim["amount_paid"]
    )


def claims_to_carry_on() -> list[str]:
    """Return the claims a run carries on before it starts, in queue order."""
    found = []
    for summary in api.list_claims():
        if summary["status"] == "in_progress" or (
            summary["status"] == "decided" and summary["decision"] == "approve"
        ):
            claim = api.get_claim(summary["claim_id"])
            if is_unfinished(claim):
                found.append(claim["claim_id"])
    return found


def unfinished_run() -> int | None:
    """Return the latest run if it never finished, as when its process was killed."""
    try:
        run = api.get_latest_run()
    except api.BackendError as error:
        if error.status == NOT_FOUND:
            return None
        raise
    return run["run_id"] if run["status"] == "running" else None


def outcome(claim_id: str, error: str | None) -> tuple[str, str]:
    """Say how a worked claim stands: its outcome and a line for the orchestrator."""
    claim = api.get_claim(claim_id)
    decision = claim["decision"]
    if claim["status"] in ("failed", "needs_handler") or decision is None:
        line = f"{claim_id}  failed: {claim['failure'] or error}"
        if claim["status"] == "needs_handler":
            line += " (failed twice, so it needs a handler)"
        return "failed", line
    line = f"{claim_id}  {decision['decision']}  ${decision['payout']:,.2f}"
    if claim["status"] == "waiting_for_sign_off":
        line += " (waiting for a handler's sign-off)"
    if error:
        line += f" (the agent then failed: {error})"
    return decision["decision"], line
