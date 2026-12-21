import sqlite3
from contextlib import closing

import pytest


def line(description, amount, kind="item", **counts):
    return {
        "description": description,
        "amount": amount,
        "kind": kind,
        "quantity": 1,
        "nights": 0,
        "hours": 0,
    } | counts


def payout(client, claim_id, benefit, lines, paid_by_others=0):
    body = {"benefit": benefit, "lines": lines, "paid_by_others": paid_by_others}
    return client.post(f"/api/claims/{claim_id}/payout", json=body)


SUITCASE = [
    line("Hard-shell suitcase", 239.99),
    line("Three T-shirts", 74.97, quantity=3),
]


def test_the_labs_suitcase_on_a_premium_policy(client):
    response = payout(client, "CLM-1001", "baggage", SUITCASE, 100)
    assert response.status_code == 200
    assert response.json() == {
        "calculation": [
            {"step": "Hard-shell suitcase", "amount": 239.99},
            {"step": "Three T-shirts", "amount": 74.97},
            {"step": "Less what others have paid or refunded", "amount": -100.0},
            {"step": "Less the deductible", "amount": -50.0},
        ],
        "payout": 164.96,
        "needs_sign_off": False,
    }


def test_an_economy_policy_limits_each_item(client):
    result = payout(client, "CLM-1007", "baggage", SUITCASE, 100).json()
    assert result["calculation"][0] == {
        "step": "Hard-shell suitcase, limited to $150.00",
        "amount": 150.0,
    }
    assert result["payout"] == 24.97


def test_electronics_plus_raises_the_electronics_limit(client):
    laptop = [line("Laptop", 1100, kind="electronics")]
    with_add_on = payout(client, "CLM-1009", "baggage", laptop).json()
    without = payout(client, "CLM-1001", "baggage", laptop).json()
    assert with_add_on["payout"] == 1050.0
    assert with_add_on["needs_sign_off"] is True
    assert without["payout"] == 250.0


def test_cash_is_capped(client):
    result = payout(client, "CLM-1001", "baggage", [line("Cash", 250, "cash")]).json()
    assert result["calculation"][0] == {
        "step": "Cash, up to $100 in all",
        "amount": 100,
    }
    assert result["payout"] == 50.0


def test_the_benefit_maximum_applies(client):
    items = [line(f"Item {n}", 300) for n in range(6)]
    result = payout(client, "CLM-1001", "baggage", items).json()
    assert result["calculation"][-1] == {
        "step": "Less the amount over the maximum of $1,500",
        "amount": -250.0,
    }
    assert result["payout"] == 1500.0


def test_hotels_meals_and_nothing_left_to_pay(client):
    delay = [
        line("Hotel", 900, "hotel", nights=2),
        line("Meals", 200, "meals_without_receipts", hours=30),
    ]
    result = payout(client, "CLM-1001", "trip_delay", delay).json()
    assert [s["amount"] for s in result["calculation"]] == [700.0, 70.0]
    assert result["payout"] == 770.0
    refunded = payout(client, "CLM-1001", "trip_delay", delay[:1], 800).json()
    assert refunded["payout"] == 0.0
    assert refunded["calculation"][-1]["step"] == "Nothing is left to pay"


def test_trip_cancellation_is_capped_at_the_trip_cost(client):
    lines = [line("Prepaid trip", 3500, "expense")]
    result = payout(client, "CLM-1019", "trip_cancellation", lines).json()
    assert result["payout"] == 1400.0


@pytest.mark.parametrize(("amount", "held"), [(1050, False), (1050.01, True)])
def test_sign_off_is_needed_just_over_the_limit(client, amount, held):
    bill = [line("Hospital bill", amount, "expense")]
    result = payout(client, "CLM-1001", "emergency_medical", bill).json()
    assert result["needs_sign_off"] is held


def test_the_limit_comes_from_the_settings(client, database):
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE settings SET payout_approval_limit = 500")
    bill = [line("Hospital bill", 650, "expense")]
    result = payout(client, "CLM-1001", "emergency_medical", bill).json()
    assert result["payout"] == 600.0
    assert result["needs_sign_off"] is True


@pytest.mark.parametrize(
    "body",
    [
        {"benefit": "jewelry", "lines": [line("Ring", 10)], "paid_by_others": 0},
        {"benefit": "baggage", "lines": [line("Ring", 10, "gem")], "paid_by_others": 0},
        {"benefit": "baggage", "lines": [line("Ring", -1)], "paid_by_others": 0},
        {"benefit": "baggage", "lines": [], "paid_by_others": 0},
        {
            "benefit": "baggage",
            "lines": [line("Ring", 10)],
            "paid_by_others": 0,
            "x": 1,
        },
        {
            "benefit": "baggage",
            "lines": [{"description": "Ring", "amount": 10, "kind": "item"}],
            "paid_by_others": 0,
        },
    ],
)
def test_invalid_requests_are_refused(client, body):
    response = client.post("/api/claims/CLM-1001/payout", json=body)
    assert response.status_code == 422
    assert "Ring" not in response.text


def test_a_non_finite_amount_is_refused(client):
    body = '{"benefit": "baggage", "lines": [], "paid_by_others": NaN}'
    response = client.post(
        "/api/claims/CLM-1001/payout",
        content=body,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422


def test_an_unknown_claim_is_not_found(client):
    assert payout(client, "CLM-9999", "baggage", SUITCASE).status_code == 404
