import pytest


def start(client, claim_id, thread="t"):
    return client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread})


def fail(client, claim_id, thread="t"):
    start(client, claim_id, thread)
    return client.post(
        f"/api/claims/{claim_id}/failure", json={"error": "Boom", "counts": True}
    ).json()


def test_a_run_starts_with_an_empty_list(client):
    assert client.get("/api/runs/latest").status_code == 404
    run = client.post("/api/runs", json={"cap": 5}).json()
    assert (run["cap"], run["status"], run["todos"]) == (5, "running", [])
    assert client.get("/api/runs/latest").json() == run


def test_todos_are_replaced_in_order(client):
    run_id = client.post("/api/runs", json={"cap": 0}).json()["run_id"]
    url = f"/api/runs/{run_id}/todos"
    first = [{"text": "CLM-1001", "status": "to_do"}, {"text": "B", "status": "to_do"}]
    assert client.put(url, json={"todos": first}).json()["todos"] == first
    second = [{"text": "B", "status": "done"}, {"text": "CLM-1001", "status": "done"}]
    assert client.put(url, json={"todos": second}).json()["todos"] == second
    bad = [{"text": "B", "status": "maybe"}]
    assert client.put(url, json={"todos": bad}).status_code == 422
    assert client.put("/api/runs/99/todos", json={"todos": []}).status_code == 404


def test_a_run_is_finished_once_with_its_summary(client):
    run_id = client.post("/api/runs", json={"cap": 1}).json()["run_id"]
    url = f"/api/runs/{run_id}/finish"
    run = client.post(url, json={"status": "finished", "summary": "All done"}).json()
    assert (run["status"], run["summary"]) == ("finished", "All done")
    assert run["finished_at"]
    assert client.get("/api/runs/latest").json()["summary"] == "All done"
    assert (
        client.post(url, json={"status": "stopped", "summary": "x"}).status_code == 409
    )
    assert (
        client.post(
            url.replace(str(run_id), "99"), json={"status": "stopped", "summary": "x"}
        ).status_code
        == 404
    )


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
