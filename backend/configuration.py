"""The routes for the claim agent's configuration in versions.

The claim agent reads its version without any scores. The dashboard lists every
version with its record, its scores and what it changed from the one before.
"""

from fastapi import APIRouter
from sqlalchemy import select

from backend.connection import Database
from backend.database import agent_versions
from backend.diffs import diff_lines
from backend.models import Configuration, ConfigurationVersion, VersionNumber
from backend.version_scores import version_scores
from backend.versions import current_version, find_version, to_configuration

router = APIRouter(prefix="/api")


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
    rows = list(
        db.execute(
            select(agent_versions).order_by(agent_versions.c.version.desc())
        ).mappings()
    )
    by_number = {row["version"]: row for row in rows}
    found = []
    for row in rows:
        before = by_number.get(row["base_version"] or 0)
        found.append(
            ConfigurationVersion(
                **row,
                current=row["version"] == current,
                scores=version_scores(db, row["version"]),
                diff=diff_lines(before["instructions"], row["instructions"])
                if before
                else [],
            )
        )
    return found
