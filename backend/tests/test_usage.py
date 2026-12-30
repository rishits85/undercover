import pytest

from backend import main


def started(client, claim_id="CLM-1001"):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": "t-1"})


def a_run(client):
    body = {"version": 1, "concurrency": 3, "model": "m", "reasoning_effort": "low"}
    return client.post("/api/dispatches", json=body).json()["run_id"]


def model_call(client, run_id, cost=0.0125, claim_id="CLM-1001"):
    return client.post(
        f"/api/claims/{claim_id}/model-calls",
        json={
            "run_id": run_id,
            "model": "openai/gpt-6-luna",
            "input_tokens": 1200,
            "output_tokens": 80,
            "cost": cost,
        },
    )


def test_a_model_call_is_recorded_with_its_run_or_none(client):
    started(client)
    run_id = a_run(client)
    with_run = model_call(client, run_id).json()
    without = model_call(client, 0, cost=0.005).json()
    assert (with_run["run_id"], with_run["thread_id"]) == (run_id, "t-1")
    assert with_run["input_tokens"] == 1200
    assert without["run_id"] is None
    assert client.get("/api/claims/CLM-1001").json()["cost"] == 0.0175


def test_a_model_call_needs_a_started_claim_and_a_known_run(client):
    assert model_call(client, 0).status_code == 409
    started(client)
    assert model_call(client, 99).status_code == 404
    assert model_call(client, 0, claim_id="CLM-9999").status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        {"input_tokens": -1},
        {"cost": -0.01},
        {"model": ""},
        {"model": "m" * 201},
        {"run_id": -1},
        {"extra": 1},
    ],
)
def test_invalid_model_calls_are_refused(client, change):
    started(client)
    body = {
        "run_id": 0,
        "model": "openai/gpt-6-luna",
        "input_tokens": 1,
        "output_tokens": 1,
        "cost": 0.0,
    } | change
    response = client.post("/api/claims/CLM-1001/model-calls", json=body)
    assert response.status_code == 422


def test_a_non_finite_cost_is_refused(client):
    started(client)
    body = (
        '{"run_id": 0, "model": "m", "input_tokens": 1, "output_tokens": 1,'
        ' "cost": Infinity}'
    )
    response = client.post(
        "/api/claims/CLM-1001/model-calls",
        content=body,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422


def clock(monkeypatch, *times):
    """Make the backend's work clock read the given times, in order."""
    readings = iter(times)
    monkeypatch.setattr(main, "precise_now", lambda: next(readings))


def test_work_is_timed_and_totalled_across_stretches(monkeypatch, client):
    started(client)
    clock(
        monkeypatch,
        "2026-12-26T10:00:00.000+00:00",
        "2026-12-26T10:00:02.500+00:00",
        "2026-12-26T11:00:00.000+00:00",
        "2026-12-26T11:00:01.000+00:00",
    )
    first = client.post("/api/claims/CLM-1001/work", json={"run_id": 0, "agent": 0})
    work_id = first.json()["work_id"]
    assert first.json()["finished_at"] is None
    finished = client.post(f"/api/work/{work_id}/finish").json()
    assert finished["seconds"] == 2.5
    assert client.post(f"/api/work/{work_id}/finish").status_code == 409

    second = client.post("/api/claims/CLM-1001/work", json={"run_id": 0, "agent": 2})
    assert second.json()["agent"] == 2
    client.post(f"/api/work/{second.json()['work_id']}/finish")
    assert client.get("/api/claims/CLM-1001").json()["seconds"] == 3.5


def test_work_is_checked(client):
    assert (
        client.post(
            "/api/claims/CLM-1001/work", json={"run_id": 0, "agent": 0}
        ).status_code
        == 409
    )
    started(client)
    for body in ({"run_id": 0, "agent": 26}, {"run_id": 0}, {"agent": 0}):
        response = client.post("/api/claims/CLM-1001/work", json=body)
        assert response.status_code == 422
    assert client.post("/api/work/999/finish").status_code == 404
    assert client.post("/api/work/0/finish").status_code == 422


def test_an_unworked_claim_has_no_cost_or_time(client):
    claim = client.get("/api/claims/CLM-1001").json()
    assert (claim["cost"], claim["seconds"]) == (0.0, 0.0)
