import pytest


@pytest.mark.parametrize(
    "path",
    [
        "/api/claims/CLM-1001' OR '1'='1",
        "/api/claims/1001",
        "/api/policies/CLM-1001",
        "/api/customers/x/claims",
        "/api/claims/CLM-1001/documents/wording/sections/-1",
    ],
)
def test_malformed_ids_are_refused(client, path):
    assert client.get(path).status_code == 422


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/claims/CLM-1001/start", {"thread_id": "t", "status": "decided"}),
        ("/api/claims/CLM-1001/start", {"thread_id": "t" * 101}),
        ("/api/claims/CLM-1001/rerun", {"feedback": "x" * 4001}),
        ("/api/claims/CLM-1001/rerun", {"handler_id": "HND-01", "feedback": "x"}),
        (
            "/api/dispatches",
            {
                "version": 1,
                "concurrency": 3,
                "model": "m",
                "reasoning_effort": "x" * 21,
            },
        ),
    ],
)
def test_unbounded_or_unknown_fields_are_refused(client, path, body):
    assert client.post(path, json=body).status_code == 422


@pytest.mark.parametrize("payout", ["NaN", "Infinity"])
def test_a_payout_must_be_a_real_amount(client, payout):
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "t"})
    body = (
        f'{{"decision": "approve", "payout": {payout}, "section": "S", "reason": "R"}}'
    )
    response = client.post(
        "/api/claims/CLM-1001/decision",
        content=body,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert client.get("/api/claims/CLM-1001").json()["decision"] is None
