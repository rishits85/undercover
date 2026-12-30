"""UnderCover's rules for working the queue, which the dispatcher and harness apply."""

from typing import Any

from agent import api

IN_QUEUE = ("waiting", "failed")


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


def claims_to_dispatch() -> list[str]:
    """Return the claims a dispatch works, in order.

    Claims left in progress come first, then approvals decided but not paid,
    then waiting and failed claims, oldest submitted first.
    """
    summaries = api.list_claims()
    in_progress = [s["claim_id"] for s in summaries if s["status"] == "in_progress"]
    unpaid = [
        s["claim_id"]
        for s in summaries
        if s["status"] == "decided"
        and s["decision"] == "approve"
        and is_unfinished(api.get_claim(s["claim_id"]))
    ]
    queue = sorted(
        (s for s in summaries if s["status"] in IN_QUEUE),
        key=lambda s: (s["submitted_on"], s["claim_id"]),
    )
    return [*in_progress, *unpaid, *(s["claim_id"] for s in queue)]


def outcome(claim_id: str) -> str:
    """Say in a line how a worked claim stands."""
    claim = api.get_claim(claim_id)
    decision = claim["decision"]
    match claim["status"]:
        case "needs_handler":
            return f"{claim_id}  failed twice, left for a handler: {claim['failure']}"
        case "failed":
            return f"{claim_id}  failed: {claim['failure']}"
        case "in_progress" if decision is None:
            return f"{claim_id}  still in progress"
    if decision is None:
        return f"{claim_id}  not started"
    line = f"{claim_id}  {decision['decision']}  ${decision['payout']:,.2f}"
    if claim["status"] == "waiting_for_sign_off":
        line += " (waiting for a handler's sign-off)"
    elif claim["status"] == "in_progress":
        line += " (not paid yet)"
    return line
