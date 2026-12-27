import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from agent import api, checkpoints, service
from backend.main import app
from backend.tests.conftest import (
    agent_calls,
    client,
    database,
    jev,
    test_signing_key,
)

__all__ = ["agent_calls", "client", "database", "jev", "test_signing_key"]


@pytest.fixture(autouse=True)
def backend(monkeypatch):
    """Send the agent's requests to the test backend."""
    monkeypatch.setattr(api, "client", lambda: TestClient(app))


@pytest.fixture(autouse=True)
def saver(monkeypatch):
    """Give every test its own saver; a "restart" builds a new graph on it."""
    fresh = InMemorySaver()
    monkeypatch.setattr(checkpoints.Savers, "memory", fresh)
    monkeypatch.setattr(checkpoints.Savers, "pool", None)
    return fresh


@pytest.fixture(autouse=True)
def no_provider(monkeypatch):
    """Ignore the provider, model, Langfuse keys and database chosen in .env."""
    for name in (
        "MODEL_PROVIDER",
        "MODEL_NAME",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "DATABASE_URL",
    ):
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


@pytest.fixture
def agent():
    """The agent's service, started as npm run dev starts it."""
    with TestClient(service.app) as client:
        yield client
        # The marking of runs a restart ended reads this test's database
        service.app.state.marking.join()
