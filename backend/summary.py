"""The summary of a run for the handlers, built from the records with no model."""

from backend.models import RunClaim


def dollars(amount: float) -> str:
    return f"${amount:,.2f}"


def ids(claims: list[RunClaim]) -> str:
    return ", ".join(claim.claim_id for claim in claims)


def build_summary(claims: list[RunClaim]) -> str:
    """Say how a run's claims stand: decisions, held payouts and what's left."""
    decided = [c for c in claims if c.status == "decided"]
    held = [c for c in claims if c.status == "waiting_for_sign_off"]
    approved = sum(c.decision == "approve" for c in decided) + len(held)
    declined = sum(c.decision == "decline" for c in decided)
    referred = sum(c.decision == "refer" for c in decided)
    lines = [
        f"Worked {len(claims)} claims: {approved} approved, {declined} declined"
        f" and {referred} referred."
    ]
    if held:
        payouts = ", ".join(f"{c.claim_id} ({dollars(c.payout or 0)})" for c in held)
        lines.append(f"Waiting for a handler's sign-off: {payouts}.")
    for status, label in (
        ("needs_handler", "Left for a handler"),
        ("failed", "Failed"),
        ("in_progress", "Still in progress"),
        ("waiting", "Not started"),
    ):
        left = [c for c in claims if c.status == status]
        if left:
            lines.append(f"{label}: {ids(left)}.")
    return " ".join(lines)
