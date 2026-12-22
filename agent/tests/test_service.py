import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from agent import harness, provider, service
from agent.tests.test_agent import call
from agent.tests.test_graph import decision, model


@pytest.fixture
def agent():
    with TestClient(service.app) as client:
        yield client


def test_health(agent):
    assert agent.get("/api/health").json() == {"status": "ok"}


def test_resume_answers_at_once_and_carries_on_in_the_background(monkeypatch, agent):
    carried = []
    monkeypatch.setattr(service, "carry_on", carried.append)
    response = agent.post("/api/claims/CLM-1002/resume")
    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}
    assert carried == ["CLM-1002"]


@pytest.mark.parametrize("claim_id", ["1002", "CLM-12a", "clm-1002"])
def test_resume_refuses_a_bad_claim_id(agent, claim_id):
    assert agent.post(f"/api/claims/{claim_id}/resume").status_code == 422


def test_a_sign_off_reaching_the_service_pays_the_claim(monkeypatch, client, agent):
    stub = model(call("get_claim"), decision(payout=1350.0), AIMessage("Approved."))
    monkeypatch.setattr(provider, "model", lambda: stub)
    harness.run_claim_graph("CLM-1002", "t-1")
    client.post("/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-01"})

    assert agent.post("/api/claims/CLM-1002/resume").status_code == 202
    claim = client.get("/api/claims/CLM-1002").json()
    assert (claim["status"], claim["amount_paid"]) == ("decided", 1350.0)
    assert claim["payment"]["signed_off_by"] == "Dana Whitfield"

    agent.post("/api/claims/CLM-1002/resume")
    assert client.get("/api/claims/CLM-1002").json()["amount_paid"] == 1350.0


def test_resume_leaves_a_claim_with_nothing_to_carry_on(monkeypatch, client, agent):
    monkeypatch.setattr(provider, "model", lambda: pytest.fail("no model"))
    assert agent.post("/api/claims/CLM-1001/resume").status_code == 202
    assert client.get("/api/claims/CLM-1001").json()["status"] == "waiting"


def test_every_operation_follows_the_api_rules(agent):
    schema = agent.get("/openapi.json").json()
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            name = f"{method.upper()} {path}"
            assert operation.get("operationId"), name
            assert operation.get("description"), name
            assert "\n" not in operation["description"], name
            assert all(p["required"] for p in operation.get("parameters", [])), name
            assert "requestBody" not in operation, name
