"""The routes that show the platform's settings and let a senior handler change them."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import insert, select

from backend.auth import senior_handler
from backend.connection import Database, now
from backend.database import settings
from backend.models import AllowedModel, Handler, Settings, SettingsValues
from backend.settings import allowed_models, current_settings, to_settings

router = APIRouter(prefix="/api")


@router.get("/settings", operation_id="get_settings")
def get_settings(db: Database) -> Settings:
    """Get the platform's settings as they stand, with who changed them and when."""
    return current_settings(db)


@router.get("/settings/changes", operation_id="list_settings_changes")
def list_settings_changes(db: Database) -> list[Settings]:
    """List every version of the settings, newest first."""
    rows = db.execute(select(settings).order_by(settings.c.settings_id.desc()))
    return [to_settings(row) for row in rows.mappings()]


@router.put("/settings", operation_id="update_settings")
def update_settings(
    request: SettingsValues,
    db: Database,
    handler: Annotated[Handler, Depends(senior_handler("change settings"))],
) -> Settings:
    """Change the settings as a handler who can sign off over the limit."""
    db.execute(
        insert(settings).values(
            values=request.model_dump_json(),
            changed_by=handler.name,
            changed_at=now(),
        )
    )
    return current_settings(db)


@router.get("/models", operation_id="list_models")
def list_models() -> list[AllowedModel]:
    """List the models the claim agent may use, with their efforts and prices."""
    return allowed_models()
