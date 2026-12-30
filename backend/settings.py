"""The platform's settings, which every part of the backend reads from here.

The routes that show and change them are in backend/settings_routes.py.

The settings are kept in versions: each change is a new row with who made it
and when, and the newest is current. A round works to the row it started with.
The models the claim agent may use are set in data/models.json, or, with
MODEL_NAME set, are that model alone, at no reasoning effort and no price.
"""

import json
import os

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, func, select

from backend.database import load, settings
from backend.models import AllowedModel, Settings

DEFAULT_EFFORT = "default"


def to_settings(row: RowMapping) -> Settings:
    return Settings(
        **json.loads(row["values"]),
        settings_id=row["settings_id"],
        changed_by=row["changed_by"],
        changed_at=row["changed_at"],
    )


def current_settings(db: Connection) -> Settings:
    """Return the settings as they stand now."""
    newest = select(func.max(settings.c.settings_id)).scalar_subquery()
    row = db.execute(select(settings).where(settings.c.settings_id == newest))
    return to_settings(row.mappings().one())


def settings_version(db: Connection, settings_id: int) -> Settings:
    """Return the settings as they stood in one version, as a round works to."""
    row = db.execute(select(settings).where(settings.c.settings_id == settings_id))
    found = row.mappings().one_or_none()
    if found is None:
        raise HTTPException(404, f"Settings {settings_id} not found")
    return to_settings(found)


def approval_limit(db: Connection) -> float:
    """Return the largest payout that can be paid without a handler's sign-off."""
    return current_settings(db).approval_limit


def allowed_models() -> list[AllowedModel]:
    """Return the models the claim agent may use, with their efforts and prices."""
    if name := os.getenv("MODEL_NAME"):
        return [
            AllowedModel(
                model=name,
                reasoning_efforts=[DEFAULT_EFFORT],
                input_price=0,
                output_price=0,
            )
        ]
    return [AllowedModel(**model) for model in load("models.json")]
