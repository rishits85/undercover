import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from agent import dispatcher, harness, service
from agent.tests.test_dispatcher import agents, decide


def queue(client):
    return [(c["claim_id"], c["status"]) for c in client.get("/api/claims").json()]


def tiny_scripts(run_id, held="CLM-1020"):
    """Decide each tiny copy, approving one over the limit so it is held."""
    return {
        f"CLM-{run_id}0{original[4:]}": (
            decide(original, "approve", 1350) if original == held else decide(original),
            {},
        )
        for original in ("CLM-1007", "CLM-1015", "CLM-1017", "CLM-1020", "CLM-1021")
    }


def test_an_evaluation_works_its_copies_and_leaves_the_queue_alone(
    monkeypatch, client, saver, database
):
    before = queue(client)
    agents(monkeypatch, tiny_scripts(1))
    run_id = dispatcher.run_evaluation("evaluation", True, 5)
    assert run_id == 1
    assert queue(client) == before

    evaluation = client.get(f"/api/evaluations/{run_id}").json()
    assert evaluation["run"]["status"] == "finished"
    statuses = {c["copy_of"]: c["status"] for c in evaluation["claims"]}
    assert statuses["CLM-1020"] == "waiting_for_sign_off"
    assert set(statuses.values()) <= {"decided", "waiting_for_sign_off"}
    rows = {c["copy_of"]: c for c in evaluation["claims"]}
    assert rows["CLM-1020"]["agent_decision"] == "approve"
    assert rows["CLM-1020"]["agent_payout"] == 1350

    held = client.get(f"/api/claims/CLM-{run_id}01020").json()
    assert list(saver.list({"configurable": {"thread_id": held["thread_id"]}})) == []
    decided = client.get(f"/api/claims/CLM-{run_id}01007").json()
    assert list(saver.list({"configurable": {"thread_id": decided["thread_id"]}}))

    with closing(sqlite3.connect(database)) as db:
        runs = {r for (r,) in db.execute("SELECT DISTINCT run_id FROM work")}
    assert runs == {run_id}


def test_a_dispatch_never_carries_on_a_copy(monkeypatch, client, only):
    only("CLM-1001")
    agents(monkeypatch, tiny_scripts(1) | {"CLM-1001": (decide("CLM-1001"), {})})
    dispatcher.run_evaluation("evaluation", True, 5)
    client.post("/api/claims/CLM-101007/start", json={"thread_id": "left"})
    assert dispatcher.claims.claims_to_dispatch() == ["CLM-1001"]


def test_an_evaluation_that_breaks_shows_as_stopped(monkeypatch, client):
    def broken(state):
        raise RuntimeError("Boom")

    monkeypatch.setattr(dispatcher, "list_claims", broken)
    with pytest.raises(RuntimeError):
        dispatcher.run_evaluation("held_out", True, 2)
    [evaluation] = client.get("/api/evaluations").json()
    assert evaluation["run"]["status"] == "stopped"


def test_each_copy_is_tagged_with_its_evaluation(monkeypatch, client):
    tags = []
    real = harness.run_claim

    def run_claim(claim_id, run_id=0, agent=0, run_tag="", configuration=None):
        tags.append(run_tag)
        return real(claim_id, run_id, agent, run_tag, configuration)

    monkeypatch.setattr(harness, "run_claim", run_claim)
    agents(monkeypatch, tiny_scripts(1))
    run_id = dispatcher.run_evaluation("evaluation", True, 2)
    assert set(tags) == {f"evaluation-{run_id}"}


def test_the_service_starts_an_evaluation_under_the_one_run_lock(monkeypatch):
    started = []
    monkeypatch.setattr(
        service.dispatcher,
        "run_evaluation",
        lambda *args: started.append(args),
    )
    with TestClient(service.app) as agent:
        body = {"labelled_set": "held_out", "tiny": True, "concurrency": 5}
        assert agent.post("/api/evaluations", json=body).status_code == 202
        assert started == [("held_out", True, 5)]
        service.OneRun.lock.acquire()
        try:
            refused = agent.post("/api/evaluations", json=body)
            dispatch = agent.post("/api/dispatches", json={"concurrency": 3})
        finally:
            service.OneRun.lock.release()
        assert (refused.status_code, dispatch.status_code) == (409, 409)
        bad = agent.post("/api/evaluations", json=body | {"labelled_set": "harder"})
        assert bad.status_code == 422
