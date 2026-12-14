from pathlib import Path

from agent import api
from agent.tools import CLAIM_TOOLS

AGENT = Path(__file__).parent.parent


def test_only_the_api_module_calls_the_backend():
    for path in AGENT.glob("*.py"):
        if path.name != "api.py":
            text = path.read_text(encoding="utf-8")
            assert "httpx" not in text, path.name
            assert "api.call(" not in text, path.name


def test_the_backend_url_comes_from_the_environment(monkeypatch):
    monkeypatch.undo()
    assert str(api.client().base_url) == api.DEFAULT_URL
    monkeypatch.setenv("UNDERCOVER_API", "http://backend:9000")
    assert str(api.client().base_url) == "http://backend:9000"


def test_the_claim_agent_cannot_name_another_claim():
    assert [t.name for t in CLAIM_TOOLS if "claim_id" in t.args] == []
