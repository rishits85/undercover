import json
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from openrouter.components import DecisionsResponse

from backend import agent_client, auth, judge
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


TEST_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())
DANA = "dana.whitfield@undercover.example"
MARCUS = "marcus.oyelaran@undercover.example"


def token_for(email, key=TEST_KEY, audience="authenticated", expires_in=3600):
    """Sign a token as Supabase Auth would, with the tests' own key."""
    claims = {"email": email, "aud": audience, "exp": int(time.time()) + expires_in}
    return jwt.encode(claims, key, algorithm="ES256")


def signed_in(email):
    """The headers of a handler signed in with the given email."""
    return {"Authorization": f"Bearer {token_for(email)}"}


@pytest.fixture(autouse=True)
def test_signing_key(monkeypatch):
    """Check sign-ins against the tests' key in place of Supabase's."""
    monkeypatch.setattr(auth, "signing_key", lambda _: TEST_KEY.public_key())


@pytest.fixture
def client():
    """A client signed in as Dana Whitfield, who can sign off over the limit."""
    return TestClient(app, headers=signed_in(DANA))


@pytest.fixture
def anonymous():
    """A client that hasn't signed in."""
    return TestClient(app)


class AgentCalls(list):
    """The paths of the calls the agent service got, with their bodies in `bodies`,
    and its answer in `status` and `detail`."""

    def __init__(self):
        super().__init__()
        self.bodies = []
        self.status = 202
        self.detail = "accepted"


@pytest.fixture(autouse=True)
def agent_calls(monkeypatch):
    """Stand in for the agent service, keeping the calls it gets."""
    calls = AgentCalls()

    def answer(request):
        calls.append(request.url.path)
        calls.bodies.append(json.loads(request.content or b"null"))
        if calls.status >= 400:
            return httpx.Response(calls.status, json={"detail": calls.detail})
        return httpx.Response(202, json={"status": calls.detail})

    monkeypatch.setattr(
        agent_client,
        "client",
        lambda: httpx.Client(
            base_url=agent_client.DEFAULT_URL, transport=httpx.MockTransport(answer)
        ),
    )
    return calls


def change_settings(client, **values):
    """Change some of the settings as the client's handler, keeping the rest."""
    current = client.get("/api/settings").json()
    body = {key: current[key] for key in SETTINGS} | values
    response = client.put("/api/settings", json=body)
    assert response.status_code == 200, response.text
    return response.json()


SETTINGS = (
    "approval_limit",
    "objectives",
    "noise",
    "tolerance",
    "round_spending_limit",
    "improver_concurrency",
)


def jev_answer(
    probabilities=(0.05, 0.1, 0.6, 0.25),
    score=2.05,
    grounds=0.9,
    section=0.3,
    cost=0.00002,
):
    """A response from Jev, with the grade's probabilities from F to A."""
    return DecisionsResponse.model_validate(
        {
            "model": judge.JEV,
            "answers": {
                "grade": {
                    "type": "score",
                    "score": score,
                    "probabilities": {
                        str(level): p for level, p in enumerate(probabilities)
                    },
                },
                "same_grounds": {"type": "noul", "noul": grounds},
                "same_section": {"type": "noul", "noul": section},
            },
            "usage": {"input_tokens": 300, "output_tokens": 3, "cost": cost},
        }
    )


class StubJev:
    """Stands in for OpenRouter's Decisions endpoint, keeping what it was asked.

    `answer` gives the response for a call's state, or raises to fail it."""

    def __init__(self):
        self.calls = []
        self.answer = lambda state: jev_answer()
        self.alpha = self
        self.decisions = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.answer(kwargs["state"])


@pytest.fixture(autouse=True)
def jev(monkeypatch):
    """Stand in for the judge, so no test calls it."""
    stub = StubJev()
    monkeypatch.setattr(judge, "client", lambda: stub)
    monkeypatch.delenv("MODEL_NAME", raising=False)
    return stub
