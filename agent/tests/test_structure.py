from pathlib import Path

from agent import api
from agent.tools import CLAIM_TOOLS, IMPROVER_TOOLS
from backend import agent_client

AGENT = Path(__file__).parent.parent


def test_only_the_api_module_calls_the_backend():
    for path in AGENT.glob("*.py"):
        if path.name != "api.py":
            text = path.read_text(encoding="utf-8")
            assert "httpx" not in text, path.name
            assert "api.call(" not in text, path.name
            if path.name != "improver_api.py":
                assert "import call" not in text, path.name


def test_the_improvers_client_is_apart_from_the_claim_agent():
    text = (AGENT / "improver_api.py").read_text(encoding="utf-8")
    imports = [
        line for line in text.splitlines() if line.startswith(("from", "import"))
    ]
    assert imports == ["from typing import Any", "from agent.api import call"]
    assert [t.name for t in IMPROVER_TOOLS] == [
        "read_results",
        "propose_change",
        "run_evaluation",
        "propose_recipe",
    ]
    assert not {t.name for t in IMPROVER_TOOLS} & {t.name for t in CLAIM_TOOLS}


def test_the_backend_url_comes_from_the_environment(monkeypatch):
    monkeypatch.undo()
    assert str(api.client().base_url) == api.DEFAULT_URL
    monkeypatch.setenv("UNDERCOVER_API", "http://backend:9000")
    assert str(api.client().base_url) == "http://backend:9000"


def test_the_claim_agent_cannot_name_another_claim():
    assert [t.name for t in CLAIM_TOOLS if "claim_id" in t.args] == []


def test_only_the_agent_client_calls_the_agent_from_the_backend():
    for path in (AGENT.parent / "backend").glob("*.py"):
        if path.name != "agent_client.py":
            assert "httpx" not in path.read_text(encoding="utf-8"), path.name


def test_the_agent_service_address_comes_from_the_environment(monkeypatch):
    monkeypatch.undo()
    assert str(agent_client.client().base_url) == agent_client.DEFAULT_URL
    monkeypatch.setenv("UNDERCOVER_AGENT", "http://agent:9000")
    assert str(agent_client.client().base_url) == "http://agent:9000"


def test_the_claim_agent_cant_read_the_scoreboard():
    """The claim agent's client has no way to scores, grades or the answer key."""
    names = [name for name in dir(api) if not name.startswith("_")]
    for word in ("evaluation", "grade", "score", "round", "answer", "version"):
        found = [n for n in names if word in n and n not in ALLOWED]
        assert found == [], word


ALLOWED = {"create_evaluation", "get_configuration_version"}
"""What the dispatcher needs: making an evaluation's copies, and reading one
version's instructions, model and effort, which hold no scores."""
