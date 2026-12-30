"""Reading the claim agent's configuration in versions: its instructions, model and
reasoning effort.

A version exists once a handler approves it. Version 1 is seeded from
instructions_claim.md. The current version is the newest one kept.
"""

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, func, select

from backend.database import agent_versions
from backend.models import Configuration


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
