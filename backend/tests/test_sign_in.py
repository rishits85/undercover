import pytest

from backend.tests.conftest import (
    DANA,
    MARCUS,
    OTHER_KEY,
    signed_in,
    token_for,
)

ACTIONS = [
    ("/api/dispatch-requests", {"concurrency": 3}),
    (
        "/api/evaluation-requests",
        {"labelled_set": "evaluation", "tiny": True, "concurrency": 3},
    ),
    ("/api/claims/CLM-1002/sign-off", None),
    ("/api/claims/CLM-1002/rerun", {"feedback": "F"}),
]

BAD_TOKENS = {
    "expired": token_for(DANA, expires_in=-60),
    "wrong audience": token_for(DANA, audience="anon"),
    "another key": token_for(DANA, key=OTHER_KEY),
    "not a token": "not-a-token",
}


def hold_a_payout(client):
    client.post("/api/claims/CLM-1002/start", json={"thread_id": "t-1"})
    client.post(
        "/api/claims/CLM-1002/decision",
        json={"decision": "approve", "payout": 1350, "section": "S", "reason": "R"},
    )


@pytest.mark.parametrize(("path", "body"), ACTIONS)
def test_every_action_needs_a_sign_in(client, anonymous, agent_calls, path, body):
    hold_a_payout(client)
    response = anonymous.post(path, json=body)
    assert response.status_code == 401
    assert response.json()["detail"] == "Sign in to do this"
    for name, token in BAD_TOKENS.items():
        headers = {"Authorization": f"Bearer {token}"}
        assert anonymous.post(path, json=body, headers=headers).status_code == 401, name
    assert agent_calls == []
    claim = client.get("/api/claims/CLM-1002").json()
    assert claim["status"] == "waiting_for_sign_off"
    assert claim["feedback"] == []


def test_an_email_that_isnt_a_handlers_is_refused(anonymous):
    headers = signed_in("someone@example.com")
    response = anonymous.post(
        "/api/dispatch-requests", json={"concurrency": 3}, headers=headers
    )
    assert response.status_code == 403


def test_any_handler_can_start_a_dispatch(anonymous, agent_calls):
    headers = signed_in(MARCUS)
    response = anonymous.post(
        "/api/dispatch-requests", json={"concurrency": 3}, headers=headers
    )
    assert response.status_code == 202
    assert agent_calls == ["/api/dispatches"]
