import httpx
import pytest
from fastapi.testclient import TestClient

from backend import agent_client
from backend.database import seed
from backend.main import app


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    """Give every test its own freshly seeded database."""
    path = tmp_path / "undercover.db"
    monkeypatch.setenv("UNDERCOVER_DB", str(path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    seed()
    return path


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def agent_calls(monkeypatch):
    """Stand in for the agent service, keeping the paths of the calls it gets."""
    calls = []

    def answer(request):
        calls.append(request.url.path)
        return httpx.Response(202, json={"status": "accepted"})

    monkeypatch.setattr(
        agent_client,
        "client",
        lambda: httpx.Client(
            base_url=agent_client.DEFAULT_URL, transport=httpx.MockTransport(answer)
        ),
    )
    return calls
