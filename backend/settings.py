"""The platform's settings, which every part of the backend reads from here."""

from sqlalchemy import Connection, select

from backend.database import settings


def approval_limit(db: Connection) -> float:
    """Return the largest payout that can be paid without a handler's sign-off."""
    return db.execute(select(settings.c.payout_approval_limit)).scalar_one()
