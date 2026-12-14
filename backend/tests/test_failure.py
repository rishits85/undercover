def start(client, claim_id, thread_id="t-1"):
    return client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})


def fail(client, claim_id, error="429: Rate limit exceeded"):
    return client.post(
        f"/api/claims/{claim_id}/failure", json={"error": error, "counts": True}
    )


def test_fail_an_in_progress_claim(client):
    start(client, "CLM-1001")
    response = fail(client, "CLM-1001")
    assert response.status_code == 200
    claim = response.json()
    assert claim["status"] == "failed"
    assert claim["failure"] == "429: Rate limit exceeded"
    [row] = [c for c in client.get("/api/claims").json() if c["claim_id"] == "CLM-1001"]
    assert row["status"] == "failed"
    assert row["failure"] == "429: Rate limit exceeded"


def test_fail_needs_a_claim_in_progress(client):
    response = fail(client, "CLM-1001")
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1001 is not in progress"
    start(client, "CLM-1001")
    client.post(
        "/api/claims/CLM-1001/decision",
        json={"decision": "refer", "payout": 0, "section": "S", "reason": "R"},
    )
    assert fail(client, "CLM-1001").status_code == 409


def test_fail_unknown_claim_and_empty_error(client):
    assert fail(client, "CLM-9999").status_code == 404
    start(client, "CLM-1001")
    assert fail(client, "CLM-1001", error="").status_code == 422


def test_start_a_failed_claim_again(client):
    start(client, "CLM-1001")
    client.post("/api/claims/CLM-1001/steps", json={"kind": "message", "content": "a"})
    fail(client, "CLM-1001")
    claim = start(client, "CLM-1001", "t-2").json()
    assert claim["status"] == "in_progress"
    assert claim["thread_id"] == "t-2"
    assert claim["failure"] is None
    client.post("/api/claims/CLM-1001/steps", json={"kind": "message", "content": "b"})
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert [s["thread_id"] for s in steps] == ["t-1", "t-2"]


def test_start_still_refuses_a_decided_claim(client):
    start(client, "CLM-1001")
    client.post(
        "/api/claims/CLM-1001/decision",
        json={"decision": "refer", "payout": 0, "section": "S", "reason": "R"},
    )
    response = start(client, "CLM-1001", "t-2")
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1001 is not waiting or failed"
