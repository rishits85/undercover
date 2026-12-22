import pytest


def start(client, claim_id, thread_id="t-1"):
    return client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})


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


def rerun(client, claim_id, handler_id="HND-02", feedback="The hotel receipt is real."):
    return client.post(
        f"/api/claims/{claim_id}/rerun",
        json={"handler_id": handler_id, "feedback": feedback},
    )


def approve_and_pay(client, claim_id, payout):
    start(client, claim_id)
    decide(client, claim_id, "approve", payout)
    assert pay(client, claim_id, payout).status_code == 200


def test_rerun_sends_a_paid_claim_back_with_its_history(client):
    approve_and_pay(client, "CLM-1001", 420)
    response = rerun(client, "CLM-1001")
    assert response.status_code == 200
    claim = response.json()
    assert claim["status"] == "waiting"
    assert claim["decision"] is None
    assert claim["payment"] is None
    assert claim["amount_paid"] == 420
    [earlier] = claim["earlier_decisions"]
    assert earlier["decision"] == "approve"
    assert earlier["payment"]["amount"] == 420
    [feedback] = claim["feedback"]
    assert feedback["handler_name"] == "Marcus Oyelaran"
    assert feedback["text"] == "The hotel receipt is real."


@pytest.mark.parametrize("decision", ["decline", "refer"])
def test_rerun_a_declined_or_referred_claim(client, decision):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", decision, 0)
    claim = rerun(client, "CLM-1001").json()
    assert claim["status"] == "waiting"
    assert claim["earlier_decisions"][0]["payment"] is None


def test_rerun_a_claim_waiting_for_sign_off(client):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "approve", 1350)
    assert rerun(client, "CLM-1001").json()["status"] == "waiting"


def test_rerun_needs_a_decided_claim(client):
    assert rerun(client, "CLM-1001").status_code == 409
    start(client, "CLM-1001")
    response = rerun(client, "CLM-1001")
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1001 has not been decided"


def test_rerun_unknown_ids_and_empty_feedback(client):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "refer", 0)
    assert rerun(client, "CLM-9999").status_code == 404
    assert rerun(client, "CLM-1001", handler_id="HND-99").status_code == 404
    assert rerun(client, "CLM-1001", feedback="").status_code == 422


def test_a_higher_payout_on_a_rerun_pays_the_top_up(client):
    approve_and_pay(client, "CLM-1001", 420)
    rerun(client, "CLM-1001")
    start(client, "CLM-1001", "t-2")
    assert decide(client, "CLM-1001", "approve", 500).json()["status"] == "decided"
    response = pay(client, "CLM-1001", 500)
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "The amount must be $80.00: the approved payout of $500.00"
        " less the $420.00 already paid"
    )
    assert pay(client, "CLM-1001", 80).json()["payment"]["amount"] == 80
    claim = client.get("/api/claims/CLM-1001").json()
    assert claim["payment"]["amount"] == 80
    assert claim["amount_paid"] == 500
    assert pay(client, "CLM-1001", 80).json()["amount_paid"] == 500


@pytest.mark.parametrize("payout", [420, 300])
def test_nothing_more_to_pay_on_a_rerun(client, payout):
    approve_and_pay(client, "CLM-1001", 420)
    rerun(client, "CLM-1001")
    start(client, "CLM-1001", "t-2")
    decide(client, "CLM-1001", "approve", payout)
    response = pay(client, "CLM-1001", payout)
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1001 has already been paid $420.00"


def test_a_rerun_over_the_limit_signs_off_the_top_up(client):
    approve_and_pay(client, "CLM-1001", 420)
    rerun(client, "CLM-1001")
    start(client, "CLM-1001", "t-2")
    decide(client, "CLM-1001", "approve", 1350)
    assert pay(client, "CLM-1001", 930).status_code == 403
    signed = client.post(
        "/api/claims/CLM-1001/sign-off", json={"handler_id": "HND-01"}
    ).json()
    assert signed["status"] == "in_progress"
    claim = pay(client, "CLM-1001", 930).json()
    assert claim["status"] == "decided"
    assert claim["payment"] == {
        "amount": 930,
        "paid_at": claim["payment"]["paid_at"],
        "signed_off_by": "Dana Whitfield",
        "signed_off_at": signed["decision"]["signed_off_at"],
    }
    assert claim["amount_paid"] == 1350


def test_signing_off_with_nothing_left_to_pay(client):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "approve", 1350)
    client.post("/api/claims/CLM-1001/sign-off", json={"handler_id": "HND-01"})
    pay(client, "CLM-1001", 1350)
    rerun(client, "CLM-1001")
    start(client, "CLM-1001", "t-2")
    decide(client, "CLM-1001", "approve", 1200)
    claim = client.post(
        "/api/claims/CLM-1001/sign-off", json={"handler_id": "HND-01"}
    ).json()
    assert claim["status"] == "decided"
    assert claim["payment"] is None
    assert claim["amount_paid"] == 1350


def test_each_run_keeps_its_own_steps(client):
    start(client, "CLM-1001")
    client.post("/api/claims/CLM-1001/steps", json={"kind": "message", "content": "a"})
    decide(client, "CLM-1001", "refer", 0)
    rerun(client, "CLM-1001")
    start(client, "CLM-1001", "t-2")
    client.post("/api/claims/CLM-1001/steps", json={"kind": "message", "content": "b"})
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert [(s["thread_id"], s["content"]) for s in steps] == [
        ("t-1", "a"),
        ("t-2", "b"),
    ]


def summary(client, claim_id):
    return next(
        c for c in client.get("/api/claims").json() if c["claim_id"] == claim_id
    )


def test_a_claim_sent_back_is_marked_until_the_agent_starts_it(client):
    approve_and_pay(client, "CLM-1001", 420)
    assert summary(client, "CLM-1001")["sent_back"] is False
    rerun(client, "CLM-1001")
    assert summary(client, "CLM-1001")["sent_back"] is True
    assert summary(client, "CLM-1001")["status"] == "waiting"
    assert client.get("/api/claims/CLM-1001").json()["sent_back"] is True
    assert summary(client, "CLM-1002")["sent_back"] is False

    start(client, "CLM-1001", "t-2")
    assert summary(client, "CLM-1001")["sent_back"] is False
    decide(client, "CLM-1001", "approve", 420)
    assert client.get("/api/claims/CLM-1001").json()["sent_back"] is False
