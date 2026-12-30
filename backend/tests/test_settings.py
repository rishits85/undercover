import pytest

from backend.tests.conftest import MARCUS, change_settings, signed_in


def start(client, claim_id):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": "t-1"})


def approve(client, claim_id, payout):
    return client.post(
        f"/api/claims/{claim_id}/decision",
        json={"decision": "approve", "payout": payout, "section": "S", "reason": "R"},
    ).json()


def test_seeding_makes_the_first_settings_with_the_labs_values(client):
    settings = client.get("/api/settings").json()
    assert settings["approval_limit"] == 1000.0
    assert settings["objectives"] == {"accuracy": 0.6, "grade": 1.0}
    assert settings["noise"] == {
        "accuracy": 0.1,
        "grade": 0.15,
        "cost_per_claim": 0.15,
        "seconds_per_claim": 0.15,
    }
    assert settings["tolerance"]["cost_per_claim"] == 1.0
    assert settings["tolerance"]["seconds_per_claim"] == 0.25
    assert settings["round_spending_limit"] == 0.5
    assert settings["improver_concurrency"] == 25
    assert settings["changed_by"] == "UnderCover"


def test_a_change_is_a_new_version_with_who_and_when(client):
    changed = change_settings(client, round_spending_limit=0.75)
    assert changed["round_spending_limit"] == 0.75
    assert changed["changed_by"] == "Dana Whitfield"
    assert changed["changed_at"]
    changes = client.get("/api/settings/changes").json()
    assert [c["round_spending_limit"] for c in changes] == [0.75, 0.5]
    assert [c["settings_id"] for c in changes] == [2, 1]


def test_only_a_handler_who_signs_off_over_the_limit_changes_settings(client):
    body = client.get("/api/settings").json()
    for key in ("settings_id", "changed_by", "changed_at"):
        body.pop(key)
    response = client.put(
        "/api/settings",
        json=body | {"approval_limit": 5000},
        headers=signed_in(MARCUS),
    )
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Marcus Oyelaran can't sign off payouts over $1,000.00,"
        " so can't change settings"
    )
    assert len(client.get("/api/settings/changes").json()) == 1


def test_changing_settings_needs_a_sign_in(client, anonymous):
    body = client.get("/api/settings").json()
    assert anonymous.put("/api/settings", json=body).status_code == 401


@pytest.mark.parametrize(
    "values",
    [
        {"approval_limit": 0},
        {"objectives": {"accuracy": 1.5, "grade": 1}},
        {"objectives": {"accuracy": 0.5, "grade": 4}},
        {"round_spending_limit": -1},
        {"improver_concurrency": 26},
        {"noise": {"accuracy": 0.1, "grade": 0.1, "cost_per_claim": 0.1}},
    ],
)
def test_settings_out_of_range_are_refused(client, values):
    current = client.get("/api/settings").json()
    for key in ("settings_id", "changed_by", "changed_at"):
        current.pop(key)
    response = client.put("/api/settings", json=current | values)
    assert response.status_code == 422
    assert len(client.get("/api/settings/changes").json()) == 1


def test_a_new_limit_applies_to_the_decisions_after_it(client):
    start(client, "CLM-1002")
    held = approve(client, "CLM-1002", 1500)
    assert held["status"] == "waiting_for_sign_off"
    change_settings(client, approval_limit=2000)
    assert client.get("/api/claims/CLM-1002").json()["status"] == (
        "waiting_for_sign_off"
    )
    refused = client.post("/api/claims/CLM-1002/payment", json={"amount": 1500})
    assert refused.status_code == 403
    assert refused.json()["detail"] == (
        "A payout over $1,000.00 needs a handler's sign-off"
    )
    start(client, "CLM-1003")
    assert approve(client, "CLM-1003", 1500)["status"] == "decided"
    paid = client.post("/api/claims/CLM-1003/payment", json={"amount": 1500})
    assert paid.status_code == 200
    assert client.get("/api/me").json()["approval_limit"] == 2000


def test_the_models_allowed(client):
    models = client.get("/api/models").json()
    assert [m["model"] for m in models] == [
        "openai/gpt-6-luna",
        "google/gemini-3.5-flash-lite",
        "deepseek/deepseek-v4.1-flash",
    ]
    assert models[0] == {
        "model": "openai/gpt-6-luna",
        "reasoning_efforts": ["none", "low", "medium"],
        "input_price": 0.1,
        "output_price": 0.5,
    }


def test_with_model_name_only_that_model_is_allowed(client, monkeypatch):
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert client.get("/api/models").json() == [
        {
            "model": "openrouter/free",
            "reasoning_efforts": ["default"],
            "input_price": 0,
            "output_price": 0,
        }
    ]
