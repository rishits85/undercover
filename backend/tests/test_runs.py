import pytest


def start(client, claim_id, thread="t"):
    return client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread})


def fail(client, claim_id, thread="t"):
    start(client, claim_id, thread)
    return client.post(
        f"/api/claims/{claim_id}/failure", json={"error": "Boom", "counts": True}
    ).json()


DISPATCH = {"concurrency": 3, "model": "openai/gpt-6-luna", "reasoning_effort": "low"}


def dispatch(client, **change):
    return client.post("/api/dispatches", json=DISPATCH | change).json()


def decide(client, claim_id, decision, payout):
    body = {"decision": decision, "payout": payout, "section": "S", "reason": "R"}
    return client.post(f"/api/claims/{claim_id}/decision", json=body)


def test_a_dispatch_is_created_and_is_the_latest(client):
    assert client.get("/api/dispatches/latest").status_code == 404
    run = dispatch(client)
    assert (run["kind"], run["concurrency"], run["status"]) == (
        "dispatch",
        3,
        "running",
    )
    assert (run["model"], run["reasoning_effort"]) == ("openai/gpt-6-luna", "low")
    assert (run["claims"], run["cost"], run["summary"]) == ([], 0.0, None)
    latest = client.get("/api/dispatches/latest").json()
    assert latest["run_id"] == run["run_id"]


@pytest.mark.parametrize("concurrency", [0, 26])
def test_a_dispatch_has_1_to_25_agents(client, concurrency):
    body = DISPATCH | {"concurrency": concurrency}
    assert client.post("/api/dispatches", json=body).status_code == 422


def test_a_runs_claims_keep_their_order_with_their_work(client):
    run_id = dispatch(client)["run_id"]
    url = f"/api/runs/{run_id}/claims"
    run = client.put(url, json={"claim_ids": ["CLM-1003", "CLM-1001"]}).json()
    assert [c["claim_id"] for c in run["claims"]] == ["CLM-1003", "CLM-1001"]
    assert run["claims"][0]["agent"] is None

    start(client, "CLM-1003")
    work = client.post(
        "/api/claims/CLM-1003/work", json={"run_id": run_id, "agent": 2}
    ).json()
    client.post(f"/api/work/{work['work_id']}/finish")
    client.post(
        "/api/claims/CLM-1003/model-calls",
        json={
            "run_id": run_id,
            "model": "m",
            "input_tokens": 1,
            "output_tokens": 1,
            "cost": 0.01,
        },
    )
    first = client.get("/api/dispatches/latest").json()["claims"][0]
    assert (first["status"], first["agent"], first["cost"]) == ("in_progress", 2, 0.01)
    assert first["started_at"] == work["started_at"]
    worked_by = {
        c["claim_id"]: c["worked_by"] for c in client.get("/api/claims").json()
    }
    assert worked_by["CLM-1003"] == f"Dispatch {run_id}, agent 2"
    assert worked_by["CLM-1001"] is None

    assert client.put(url, json={"claim_ids": ["CLM-9999"]}).status_code == 404
    assert client.put(url, json={"claim_ids": ["1 OR 1"]}).status_code == 422
    assert client.put("/api/runs/99/claims", json={"claim_ids": []}).status_code == 404


def test_finishing_builds_the_summary_from_the_records(client):
    run_id = dispatch(client)["run_id"]
    ids = ["CLM-1001", "CLM-1002", "CLM-1003", "CLM-1004", "CLM-1005", "CLM-1006"]
    client.put(f"/api/runs/{run_id}/claims", json={"claim_ids": [*ids, "CLM-1007"]})
    for claim_id in ids:
        start(client, claim_id)
    decide(client, "CLM-1001", "approve", 420)
    decide(client, "CLM-1002", "approve", 1350)
    decide(client, "CLM-1003", "decline", 0)
    decide(client, "CLM-1004", "refer", 0)
    fail(client, "CLM-1005")
    fail(client, "CLM-1005", "t2")

    run = client.post(f"/api/runs/{run_id}/finish", json={"status": "finished"}).json()
    assert run["status"] == "finished"
    assert run["finished_at"]
    assert run["summary"] == (
        "Worked 7 claims: 2 approved, 1 declined and 1 referred."
        " Waiting for a handler's sign-off: CLM-1002 ($1,350.00)."
        " Left for a handler: CLM-1005."
        " Still in progress: CLM-1006."
        " Not started: CLM-1007."
    )
    again = client.post(f"/api/runs/{run_id}/finish", json={"status": "stopped"})
    assert again.status_code == 409
    missing = client.post("/api/runs/99/finish", json={"status": "stopped"})
    assert missing.status_code == 404
    assert (
        client.post(f"/api/runs/{run_id}/finish", json={"summary": "x"}).status_code
        == 422
    )


def test_unfinished_runs_are_stopped(client):
    first = dispatch(client)["run_id"]
    second = dispatch(client)["run_id"]
    client.post(f"/api/runs/{second}/finish", json={"status": "finished"})
    stopped = client.post("/api/runs/stop-unfinished").json()
    assert [run["run_id"] for run in stopped] == [first]
    assert stopped[0]["status"] == "stopped"
    assert client.post("/api/runs/stop-unfinished").json() == []


def test_a_claim_failing_once_is_tried_again_and_twice_needs_a_handler(client):
    assert fail(client, "CLM-1001")["status"] == "failed"
    assert fail(client, "CLM-1001", "t2")["status"] == "needs_handler"
    claim = client.get("/api/claims/CLM-1001").json()
    assert claim["failure"] == "Boom"


def test_starting_a_handler_claim_begins_its_count_again(client):
    fail(client, "CLM-1001")
    fail(client, "CLM-1001")
    assert start(client, "CLM-1001").json()["status"] == "in_progress"
    status = client.post(
        "/api/claims/CLM-1001/failure", json={"error": "x", "counts": True}
    ).json()
    assert status["status"] == "failed"


def test_a_decision_resets_the_failure_count(client):
    fail(client, "CLM-1001")
    start(client, "CLM-1001", "t2")
    decision = {"decision": "refer", "payout": 0, "section": "S", "reason": "R"}
    client.post("/api/claims/CLM-1001/decision", json=decision)
    client.post(
        "/api/claims/CLM-1001/rerun", json={"handler_id": "HND-01", "feedback": "F"}
    )
    assert fail(client, "CLM-1001", "t3")["status"] == "failed"


@pytest.mark.parametrize("status", ["decided", "waiting_for_sign_off"])
def test_a_decided_claim_cannot_be_decided_or_started_again(client, status):
    start(client, "CLM-1001")
    payout = 1350 if status == "waiting_for_sign_off" else 420
    decision = {"decision": "approve", "payout": payout, "section": "S", "reason": "R"}
    assert (
        client.post("/api/claims/CLM-1001/decision", json=decision).status_code == 200
    )
    again = {**decision, "decision": "decline", "payout": 0}
    assert client.post("/api/claims/CLM-1001/decision", json=again).status_code == 409
    assert start(client, "CLM-1001").status_code == 409
    assert (
        client.post(
            "/api/claims/CLM-1001/failure", json={"error": "x", "counts": True}
        ).status_code
        == 409
    )


def test_a_failure_that_is_retried_at_once_does_not_count(client):
    for thread in ("t1", "t2", "t3"):
        start(client, "CLM-1001", thread)
        body = {"error": "Rate limited", "counts": False}
        claim = client.post("/api/claims/CLM-1001/failure", json=body).json()
        assert claim["status"] == "failed"
