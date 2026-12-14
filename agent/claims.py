"""UnderCover's rules for a run of the queue, which the harness and tools apply."""

from typing import Any

from agent import api

IN_QUEUE = ("waiting", "failed")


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


def settle(claim_id: str) -> None:
    """Pay an approval within the limit that was decided but not paid."""
    claim = api.get_claim(claim_id)
    decision = claim["decision"]
    if claim["status"] != "decided" or decision is None:
        return
    left = round(decision["payout"] - claim["amount_paid"], 2)
    if decision["decision"] == "approve" and left > 0:
        api.pay_claim(claim_id, left)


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
