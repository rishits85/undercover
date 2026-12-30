import pytest
from langchain_core.messages import AIMessage

from agent import harness, provider, service
from agent.tests.test_agent import call
from agent.tests.test_graph import decision, model


def test_health(agent):
    assert agent.get("/api/health").json() == {"status": "ok"}


def test_resume_answers_at_once_and_carries_on_in_the_background(monkeypatch, agent):
    carried = []
    monkeypatch.setattr(service, "carry_on", carried.append)
    response = agent.post("/api/claims/CLM-1002/resume")
    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}
    assert carried == ["CLM-1002"]


@pytest.mark.parametrize("claim_id", ["1002", "CLM-12a", "clm-1002"])
def test_resume_refuses_a_bad_claim_id(agent, claim_id):
    assert agent.post(f"/api/claims/{claim_id}/resume").status_code == 422


def test_a_sign_off_reaching_the_service_pays_the_claim(monkeypatch, client, agent):
    stub = model(call("get_claim"), decision(payout=1350.0), AIMessage("Approved."))
    monkeypatch.setattr(provider, "model", lambda _: stub)
    harness.run_claim_graph("CLM-1002", "t-1")
    client.post("/api/claims/CLM-1002/sign-off")

    assert agent.post("/api/claims/CLM-1002/resume").status_code == 202
    claim = client.get("/api/claims/CLM-1002").json()
    assert (claim["status"], claim["amount_paid"]) == ("decided", 1350.0)
    assert claim["payment"]["signed_off_by"] == "Dana Whitfield"

    agent.post("/api/claims/CLM-1002/resume")
    assert client.get("/api/claims/CLM-1002").json()["amount_paid"] == 1350.0


def test_resume_leaves_a_claim_with_nothing_to_carry_on(monkeypatch, client, agent):
    monkeypatch.setattr(provider, "model", lambda _: pytest.fail("no model"))
    assert agent.post("/api/claims/CLM-1001/resume").status_code == 202
    assert client.get("/api/claims/CLM-1001").json()["status"] == "waiting"


def test_every_operation_follows_the_api_rules(agent):
    schema = agent.get("/openapi.json").json()
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            name = f"{method.upper()} {path}"
            assert operation.get("operationId"), name
            assert operation.get("description"), name
            assert "\n" not in operation["description"], name
            assert all(p["required"] for p in operation.get("parameters", [])), name
            if "requestBody" in operation:
                body = operation["requestBody"]
                assert body["required"], name
                ref = body["content"]["application/json"]["schema"]["$ref"]
                model = schema["components"]["schemas"][ref.split("/")[-1]]
                assert set(model["properties"]) == set(model["required"]), name


def test_a_dispatch_starts_in_the_background(monkeypatch, agent):
    started = []
    monkeypatch.setattr(service.dispatcher, "run_dispatch", started.append)
    response = agent.post("/api/dispatches", json={"concurrency": 7})
    assert response.status_code == 202
    assert started == [7]
    assert not service.OneRun.lock.locked()


def test_a_second_start_is_refused_while_one_runs(monkeypatch, agent):
    started = []
    monkeypatch.setattr(service.dispatcher, "run_dispatch", started.append)
    service.OneRun.lock.acquire()
    service.OneRun.holder = "An evaluation"
    try:
        response = agent.post("/api/dispatches", json={"concurrency": 3})
    finally:
        service.OneRun.holder = ""
        service.OneRun.lock.release()
    assert response.status_code == 409
    assert response.json()["detail"] == "An evaluation is running"
    assert started == []


@pytest.mark.parametrize("body", [{"concurrency": 0}, {"concurrency": 26}, {}])
def test_a_dispatch_needs_1_to_25_agents(agent, body):
    assert agent.post("/api/dispatches", json=body).status_code == 422


def test_a_dispatch_that_breaks_frees_the_lock(monkeypatch, agent):
    def broken(concurrency):
        raise RuntimeError("Boom")

    monkeypatch.setattr(service.dispatcher, "run_dispatch", broken)
    with pytest.raises(RuntimeError):
        agent.post("/api/dispatches", json={"concurrency": 3})
    assert not service.OneRun.lock.locked()


def test_starting_marks_runs_a_restart_ended_as_stopped(client):
    body = {"version": 1, "concurrency": 3, "model": "m", "reasoning_effort": "low"}
    run_id = client.post("/api/dispatches", json=body).json()["run_id"]
    service.stop_unfinished_runs()
    assert client.get("/api/dispatches/latest").json()["run_id"] == run_id
    assert client.get("/api/dispatches/latest").json()["status"] == "stopped"


def test_starting_waits_for_the_backend(monkeypatch):
    answers = iter([service.api.Unreachable("not yet"), []])

    def stop():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(service.api, "stop_unfinished_runs", stop)
    monkeypatch.setattr(service.time, "sleep", lambda seconds: None)
    service.stop_unfinished_runs()
    assert next(answers, "done") == "done"


def test_a_round_starts_in_the_background_and_lets_go_when_it_pauses(
    monkeypatch, agent, client
):
    started = []
    monkeypatch.setattr(service.improver, "run_round", started.append)
    monkeypatch.setattr(service.dispatcher, "run_dispatch", started.append)
    response = agent.post("/api/rounds", json={"started_by": "Dana Whitfield"})
    assert response.status_code == 202
    assert started == ["Dana Whitfield"]
    assert not service.OneRun.lock.locked()
    assert agent.post("/api/dispatches", json={"concurrency": 3}).status_code == 202
    assert started == ["Dana Whitfield", 3]


def test_a_decision_while_a_dispatch_runs_is_refused_with_nothing_recorded(
    monkeypatch, agent
):
    resumed = []
    monkeypatch.setattr(
        service.improver, "resume_round", lambda *args: resumed.append(args)
    )
    service.OneRun.lock.acquire()
    service.OneRun.holder = "A dispatch"
    try:
        body = {"decision": "approve", "message": "", "handler": "Dana Whitfield"}
        refused = agent.post("/api/proposals/1/decision", json=body)
        start = agent.post("/api/rounds", json={"started_by": "Dana Whitfield"})
    finally:
        service.OneRun.holder = ""
        service.OneRun.lock.release()
    assert (refused.status_code, start.status_code) == (409, 409)
    assert refused.json()["detail"] == "A dispatch is running"
    assert resumed == []
    accepted = agent.post("/api/proposals/1/decision", json=body)
    assert accepted.status_code == 202
    assert resumed == [(1, "approve", "", "Dana Whitfield")]


def test_a_round_that_breaks_frees_the_lock(monkeypatch, agent):
    def broken(started_by):
        raise RuntimeError("Boom")

    monkeypatch.setattr(service.improver, "run_round", broken)
    with pytest.raises(RuntimeError):
        agent.post("/api/rounds", json={"started_by": "Dana Whitfield"})
    assert not service.OneRun.lock.locked()


def test_a_stopped_round_drops_its_saved_work(monkeypatch, agent):
    dropped = []
    monkeypatch.setattr(service.improver, "drop_round", dropped.append)
    assert agent.post("/api/rounds/4/stop").status_code == 202
    assert dropped == [4]


def test_starting_stops_a_round_a_restart_caught_at_work(client):
    round_id = client.post("/api/rounds", json={"started_by": "Dana Whitfield"}).json()[
        "round_id"
    ]
    service.stop_unfinished_runs()
    found = client.get(f"/api/rounds/{round_id}").json()
    assert (found["stage"], found["stopped_by"]) == ("stopped", "A restart")
