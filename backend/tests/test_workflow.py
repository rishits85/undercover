import httpx
import pytest

from backend import agent_client
from backend.tests.conftest import DANA, MARCUS, signed_in


def start(client, claim_id):
    return client.post(f"/api/claims/{claim_id}/start", json={"thread_id": "t-1"})


def decide(client, claim_id, decision, payout):
    return client.post(
        f"/api/claims/{claim_id}/decision",
        json={
            "decision": decision,
            "payout": payout,
            "section": "Section 3, Trip Delay",
            "reason": "The delay was covered.",
        },
    )


def pay(client, claim_id, amount):
    return client.post(f"/api/claims/{claim_id}/payment", json={"amount": amount})


def sign_off(client, claim_id, email=DANA):
    return client.post(f"/api/claims/{claim_id}/sign-off", headers=signed_in(email))


def test_start_claim(client):
    response = start(client, "CLM-1001")
    assert response.status_code == 200
    assert response.json()["status"] == "in_progress"
    assert response.json()["thread_id"] == "t-1"
    assert start(client, "CLM-1001").status_code == 409


def test_start_needs_a_thread_id(client):
    response = client.post("/api/claims/CLM-1001/start", json={"thread_id": ""})
    assert response.status_code == 422


def test_steps(client):
    assert (
        client.post(
            "/api/claims/CLM-1001/steps", json={"kind": "message", "content": "Hi"}
        ).status_code
        == 409
    )
    start(client, "CLM-1001")
    for kind, content in (("tool_call", "get_claim"), ("tool_result", "{}")):
        response = client.post(
            "/api/claims/CLM-1001/steps", json={"kind": kind, "content": content}
        )
        assert response.status_code == 200
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert [(s["kind"], s["content"]) for s in steps] == [
        ("tool_call", "get_claim"),
        ("tool_result", "{}"),
    ]
    assert steps[0]["step_id"] < steps[1]["step_id"]
    assert all(s["thread_id"] == "t-1" and s["created_at"] for s in steps)
    assert client.get("/api/claims/CLM-1002/steps").json() == []
    assert client.get("/api/claims/CLM-9999/steps").status_code == 404


def test_step_kind_must_be_known(client):
    start(client, "CLM-1001")
    response = client.post(
        "/api/claims/CLM-1001/steps", json={"kind": "thought", "content": "Hmm"}
    )
    assert response.status_code == 422


def test_decision_needs_a_claim_in_progress(client):
    assert decide(client, "CLM-1001", "decline", 0).status_code == 409
    assert decide(client, "CLM-9999", "decline", 0).status_code == 404


@pytest.mark.parametrize(
    ("decision", "payout", "section"),
    [
        ("approve", 0, "Section 3"),
        ("decline", 50, "Section 3"),
        ("refer", 10, "Section 3"),
        ("maybe", 0, "Section 3"),
        ("approve", -5, "Section 3"),
        ("decline", 0, ""),
    ],
)
def test_invalid_decisions(client, decision, payout, section):
    start(client, "CLM-1001")
    response = client.post(
        "/api/claims/CLM-1001/decision",
        json={
            "decision": decision,
            "payout": payout,
            "section": section,
            "reason": "Because.",
        },
    )
    assert response.status_code == 422
    assert client.get("/api/claims/CLM-1001").json()["decision"] is None


def test_approve_and_pay_within_the_limit(client):
    start(client, "CLM-1001")
    claim = decide(client, "CLM-1001", "approve", 420.0).json()
    assert claim["status"] == "decided"
    assert claim["decision"]["payout"] == 420.0
    assert claim["payment"] is None
    response = pay(client, "CLM-1001", 420.0)
    assert response.status_code == 200
    assert response.json()["status"] == "decided"
    assert response.json()["payment"]["amount"] == 420.0
    assert response.json()["payment"]["signed_off_by"] is None
    assert client.get("/api/claims/CLM-1001").json()["payment"]["amount"] == 420.0


def test_a_repeated_payment_counts_as_done(client):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "approve", 420.0)
    first = pay(client, "CLM-1001", 420.0).json()
    again = pay(client, "CLM-1001", 420.0)
    assert again.status_code == 200
    assert again.json()["payment"] == first["payment"]
    assert again.json()["amount_paid"] == 420.0
    assert pay(client, "CLM-1001", 400.0).status_code == 409


def test_a_repeated_decision_counts_as_done(client):
    start(client, "CLM-1001")
    first = decide(client, "CLM-1001", "approve", 420.0).json()
    again = decide(client, "CLM-1001", "approve", 420.0)
    assert again.status_code == 200
    assert again.json()["decision"] == first["decision"]
    assert again.json()["earlier_decisions"] == []
    assert decide(client, "CLM-1001", "approve", 400.0).status_code == 409
    assert decide(client, "CLM-1001", "decline", 0).status_code == 409


def test_a_decided_claim_cannot_be_failed(client):
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "approve", 1350.0)
    sign_off(client, "CLM-1002")
    response = client.post(
        "/api/claims/CLM-1002/failure", json={"error": "x", "counts": True}
    )
    assert response.status_code == 409


def test_queue_shows_the_decision(client):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "approve", 420.0)
    first = client.get("/api/claims").json()[0]
    assert (first["status"], first["decision"], first["payout"]) == (
        "decided",
        "approve",
        420.0,
    )


def test_payment_must_match_the_payout(client):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "approve", 420.0)
    response = pay(client, "CLM-1001", 500.0)
    assert response.status_code == 422
    assert (
        response.json()["detail"] == "The amount must be the approved payout of $420.00"
    )
    assert client.get("/api/claims/CLM-1001").json()["payment"] is None


def test_exactly_the_limit_needs_no_sign_off(client):
    start(client, "CLM-1002")
    assert decide(client, "CLM-1002", "approve", 1000.0).json()["status"] == "decided"
    assert pay(client, "CLM-1002", 1000.0).status_code == 200


def test_over_the_limit_waits_for_sign_off(client):
    start(client, "CLM-1002")
    claim = decide(client, "CLM-1002", "approve", 1350.0).json()
    assert claim["status"] == "waiting_for_sign_off"
    response = pay(client, "CLM-1002", 1350.0)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "A payout over $1,000.00 needs a handler's sign-off"
    )
    assert client.get("/api/claims/CLM-1002").json()["payment"] is None


def test_sign_off_records_who_and_when_and_hands_the_claim_back(client, agent_calls):
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "approve", 1350.0)
    assert sign_off(client, "CLM-1002", "someone@example.com").status_code == 403
    claim = sign_off(client, "CLM-1002").json()
    assert claim["status"] == "in_progress"
    assert claim["payment"] is None
    assert claim["decision"]["signed_off_by"] == "Dana Whitfield"
    assert claim["decision"]["signed_off_at"]
    assert agent_calls == ["/api/claims/CLM-1002/resume"]
    assert sign_off(client, "CLM-1002").status_code == 409
    assert agent_calls == ["/api/claims/CLM-1002/resume"]


def test_the_agent_reads_the_sign_off_as_saved(client, monkeypatch):
    seen = []

    def resume(claim_id):
        seen.append(client.get(f"/api/claims/{claim_id}").json())

    monkeypatch.setattr(agent_client, "resume_claim", resume)
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "approve", 1350.0)
    sign_off(client, "CLM-1002")
    assert seen[0]["status"] == "in_progress"
    assert seen[0]["decision"]["signed_off_by"] == "Dana Whitfield"


def test_the_sign_off_stands_when_the_agent_cannot_be_reached(client, monkeypatch):
    def refuse(request):
        raise httpx.ConnectError("Connection refused", request=request)

    monkeypatch.setattr(
        agent_client,
        "client",
        lambda: httpx.Client(
            base_url=agent_client.DEFAULT_URL, transport=httpx.MockTransport(refuse)
        ),
    )
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "approve", 1350.0)
    response = sign_off(client, "CLM-1002")
    assert response.status_code == 200
    assert response.json()["decision"]["signed_off_by"] == "Dana Whitfield"


def test_the_payment_after_a_sign_off_records_it(client):
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "approve", 1350.0)
    signed = sign_off(client, "CLM-1002").json()["decision"]
    claim = pay(client, "CLM-1002", 1350.0).json()
    assert claim["status"] == "decided"
    assert claim["payment"]["amount"] == 1350.0
    assert claim["payment"]["signed_off_by"] == "Dana Whitfield"
    assert claim["payment"]["signed_off_at"] == signed["signed_off_at"]
    assert pay(client, "CLM-1002", 1350.0).json()["amount_paid"] == 1350.0


def test_sign_off_needs_a_claim_waiting_for_it(client):
    assert sign_off(client, "CLM-1001").status_code == 409
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "approve", 420.0)
    assert sign_off(client, "CLM-1001").status_code == 409


def test_sign_off_needs_a_handler_who_can_approve(client):
    start(client, "CLM-1002")
    decide(client, "CLM-1002", "approve", 1350.0)
    response = sign_off(client, "CLM-1002", MARCUS)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Marcus Oyelaran can't sign off payouts over $1,000.00"
    )
    claim = client.get("/api/claims/CLM-1002").json()
    assert claim["status"] == "waiting_for_sign_off"
    assert claim["decision"]["signed_off_by"] is None


@pytest.mark.parametrize("decision", ["decline", "refer"])
def test_declines_and_referrals_are_decided_and_unpaid(client, decision):
    start(client, "CLM-1003")
    claim = decide(client, "CLM-1003", decision, 0).json()
    assert claim["status"] == "decided"
    assert claim["decision"]["decision"] == decision
    assert pay(client, "CLM-1003", 10.0).status_code == 409


def test_pay_needs_an_approval(client):
    start(client, "CLM-1001")
    assert pay(client, "CLM-1001", 420.0).status_code == 409


def test_list_handlers(client):
    handlers = client.get("/api/handlers").json()
    assert [h["name"] for h in handlers] == [
        "Dana Whitfield",
        "Marcus Oyelaran",
        "Priya Raman",
    ]
    assert [h["can_approve_over_limit"] for h in handlers] == [True, False, False]
    assert handlers[0]["email"] == DANA


def test_the_signed_in_handler(client, anonymous):
    me = client.get("/api/me").json()
    assert me["handler"]["name"] == "Dana Whitfield"
    assert me["handler"]["can_approve_over_limit"] is True
    assert me["approval_limit"] == 1000.0
    assert anonymous.get("/api/me").status_code == 401
