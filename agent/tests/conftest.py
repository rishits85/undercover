import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from agent import tools
from backend.main import app
from backend.tests.conftest import client, database

__all__ = ["client", "database"]


@pytest.fixture(autouse=True)
def backend(monkeypatch):
    """Send the agent's requests to the test backend."""
    monkeypatch.setattr(tools, "backend", lambda: TestClient(app))


@pytest.fixture(autouse=True)
def no_provider(monkeypatch):
    """Ignore any provider or model chosen in .env."""
    for name in ("MODEL_PROVIDER", "MODEL_NAME"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def only(database):
    """Leave only the named claims to work; every other claim is decided."""

    def leave(*claim_ids):
        marks = ", ".join("?" for _ in claim_ids)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute(
                f"UPDATE claims SET status = 'decided' WHERE claim_id NOT IN ({marks})",  # noqa: S608
                claim_ids,
            )

    return leave
