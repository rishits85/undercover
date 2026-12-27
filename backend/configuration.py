"""The claim agent's configuration in versions: its instructions, model and effort.

A version exists once a handler approves it. Version 1 is seeded from
instructions_claim.md. The current version is the newest one kept. The claim
agent reads its version without any scores.
"""

from fastapi import APIRouter, HTTPException
from sqlalchemy import Connection, RowMapping, func, select

from backend.connection import Database
from backend.database import agent_versions
from backend.models import Configuration, ConfigurationVersion, VersionNumber

router = APIRouter(prefix="/api")


def current_version(db: Connection) -> int:
    """Return the number of the current version: the newest one kept."""
    return db.execute(
        select(func.max(agent_versions.c.version)).where(
            agent_versions.c.status == "kept"
        )
    ).scalar_one()


def find_version(db: Connection, version: int) -> RowMapping:
    """Return one version's row, or raise a 404."""
    row = (
        db.execute(select(agent_versions).where(agent_versions.c.version == version))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, f"Version {version} not found")
    return row


def to_configuration(row: RowMapping) -> Configuration:
    return Configuration(
        version=row["version"],
        instructions=row["instructions"],
        model=row["model"],
        reasoning_effort=row["reasoning_effort"],
    )


@router.get("/configuration", operation_id="get_configuration")
def get_configuration(db: Database) -> Configuration:
    """Get the current version of the claim agent's configuration, with no scores."""
    return to_configuration(find_version(db, current_version(db)))


@router.get(
    "/configuration/versions/{version}", operation_id="get_configuration_version"
)
def get_configuration_version(version: VersionNumber, db: Database) -> Configuration:
    """Get one version of the claim agent's configuration, with no scores."""
    return to_configuration(find_version(db, version))


@router.get("/configuration/versions", operation_id="list_configuration_versions")
def list_configuration_versions(db: Database) -> list[ConfigurationVersion]:
    """List every version of the configuration, newest first, with its record."""
    current = current_version(db)
    rows = db.execute(
        select(agent_versions).order_by(agent_versions.c.version.desc())
    ).mappings()
    return [
        ConfigurationVersion(**row, current=row["version"] == current) for row in rows
    ]
