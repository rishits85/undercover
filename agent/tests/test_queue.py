import sqlite3
from contextlib import closing

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from agent import __main__ as cli
from agent import api, harness, orchestrator, provider
from agent.tests.test_agent import StubModel, call


def orchestrate(*ids, finish=True, summary="All done."):
    """A stub orchestrator that plans, works each claim in turn and finishes."""
    todos = [{"text": f"{i}: work it", "status": "to_do"} for i in ids]
    return StubModel(
        messages=iter(
            [
                call("list_waiting_claims"),
                call("write_todos", todos=todos),
                *[call("work_claim", claim_id=i) for i in ids],
                *([call("finish_run", summary=summary)] if finish else []),
                AIMessage(content="Finished."),
            ]
        )
    )


def drive(*ids, cap=0, llm=None, **options):
    """Run the queue with a stub orchestrator that works the given claims."""
    orchestrator.run_orchestrator(cap, llm or orchestrate(*ids, **options))


def decide(claim_id, decision, payout, *extra):
    return [
        call("get_claim"),
        call(
            "record_decision",
            decision=decision,
            payout=payout,
            section="Wording section 3, Trip Delay",
            reason="Covered.",
        ),
        *extra,
        AIMessage(content="Done."),
    ]


def subagent(monkeypatch, *messages):
    stub = StubModel(messages=iter(messages))
    monkeypatch.setattr(provider, "model", lambda: stub)


def get(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def latest(client):
    return client.get("/api/runs/latest").json()


def break_run(monkeypatch, client, *claim_ids, after=None):
    """Make the claim agent fail on the named claims, after starting them."""
    real_run = harness.run_claim_graph
    failures = []

    def run(claim_id, thread_id, llm=None):
        if claim_id not in claim_ids:
            return real_run(claim_id, thread_id, llm)
        client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})
        if after:
            after(claim_id)
        failures.append(claim_id)
        raise api.BackendError(503, "The model is unavailable")

    monkeypatch.setattr(harness, "run_claim_graph", run)
    return failures


def test_a_whole_run(monkeypatch, capsys, client, only):
    only("CLM-1001", "CLM-1002", "CLM-1003")
    pay = call("pay_claim", amount=420.0)
    subagent(
        monkeypatch,
        *decide("CLM-1001", "approve", 420.0, pay),
        *decide("CLM-1002", "approve", 1350.0),
        *decide("CLM-1003", "refer", 0),
    )
    drive("CLM-1001", "CLM-1002", "CLM-1003")

    assert capsys.readouterr().out.splitlines() == [
        "CLM-1001  approve  $420.00",
        "CLM-1002  approve  $1,350.00 (waiting for a handler's sign-off)",
        "CLM-1003  refer  $0.00",
        "Worked 3 claims: 2 approve, 1 refer",
        "All done.",
    ]
    assert get(client, "CLM-1001")["payment"]["amount"] == 420.0
    assert get(client, "CLM-1002")["status"] == "waiting_for_sign_off"
    run = latest(client)
    assert (run["status"], run["summary"]) == ("finished", "All done.")
    assert [t["text"] for t in run["todos"]] == [
        "CLM-1001: work it",
        "CLM-1002: work it",
        "CLM-1003: work it",
    ]


def test_a_run_with_nothing_waiting(capsys, client, only):
    only()
    drive(llm=orchestrate())
    assert capsys.readouterr().out.splitlines() == [
        "Worked 0 claims: none to work",
        "All done.",
    ]


def test_the_cap_leaves_the_other_claims_waiting(monkeypatch, client, only):
    only("CLM-1001", "CLM-1002", "CLM-1003")
    subagent(
        monkeypatch, *decide("CLM-1001", "refer", 0), *decide("CLM-1002", "refer", 0)
    )
    llm = orchestrate("CLM-1001", "CLM-1002", "CLM-1003")
    drive(cap=2, llm=llm)
    assert get(client, "CLM-1003")["status"] == "waiting"
    assert get(client, "CLM-1002")["status"] == "decided"
    refusal = next(
        m for m in llm.prompts[-1] if isinstance(m, ToolMessage) and "cap" in m.text
    )
    assert refusal.text == "The cap of 2 claims is reached: CLM-1003 stays waiting"
    assert latest(client)["status"] == "finished"
    assert latest(client)["cap"] == 2


def test_one_failed_claim_does_not_stop_the_run(monkeypatch, capsys, client, only):
    only("CLM-1001", "CLM-1002")
    break_run(monkeypatch, client, "CLM-1001")
    subagent(monkeypatch, *decide("CLM-1002", "refer", 0))
    drive("CLM-1001", "CLM-1002", finish=False)
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == [
        "CLM-1001  failed: 503: The model is unavailable",
        "CLM-1002  refer  $0.00",
    ]
    assert get(client, "CLM-1001")["status"] == "failed"
    assert get(client, "CLM-1002")["status"] == "decided"
    assert latest(client)["status"] == "stopped"
    assert latest(client)["summary"] == "The agent ended without finishing the run"


def test_a_failed_claim_is_tried_again_and_decided_once(monkeypatch, client, only):
    only("CLM-1001")
    real_run = harness.run_claim_graph
    attempts = []

    def run(claim_id, thread_id, llm=None):
        attempts.append(thread_id)
        if len(attempts) == 1:
            client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})
            raise api.BackendError(503, "The model is unavailable")
        return real_run(claim_id, thread_id, llm)

    monkeypatch.setattr(harness, "run_claim_graph", run)
    subagent(monkeypatch, *decide("CLM-1001", "refer", 0))
    drive("CLM-1001", "CLM-1001")
    claim = get(client, "CLM-1001")
    assert claim["status"] == "decided"
    assert claim["earlier_decisions"] == []
    assert len(set(attempts)) == 2
    assert latest(client)["status"] == "finished"


def test_a_claim_that_fails_twice_is_left_for_a_handler(
    monkeypatch, capsys, client, only
):
    only("CLM-1001")
    break_run(monkeypatch, client, "CLM-1001")
    llm = orchestrate("CLM-1001", "CLM-1001", summary="CLM-1001 needs a handler.")
    drive(llm=llm)
    assert get(client, "CLM-1001")["status"] == "needs_handler"
    assert capsys.readouterr().out.splitlines()[1] == (
        "CLM-1001  failed: 503: The model is unavailable"
        " (failed twice, so it needs a handler)"
    )
    assert latest(client)["status"] == "finished"


def test_finish_refuses_while_a_claim_is_missed(monkeypatch, client, only):
    only("CLM-1001", "CLM-1002")
    subagent(
        monkeypatch, *decide("CLM-1001", "refer", 0), *decide("CLM-1002", "refer", 0)
    )
    llm = StubModel(
        messages=iter(
            [
                call("work_claim", claim_id="CLM-1001"),
                call("finish_run", summary="Too soon."),
                call("work_claim", claim_id="CLM-1002"),
                call("finish_run", summary="Both done."),
                AIMessage(content="Finished."),
            ]
        )
    )
    drive(llm=llm)
    refused = [m.text for m in llm.prompts[2] if isinstance(m, ToolMessage)][-1]
    assert refused == (
        "Not finished: 1 claims are still waiting inside the cap, such as CLM-1002."
        " Work them first."
    )
    assert latest(client)["summary"] == "Both done."


def test_finish_refuses_while_a_retry_is_owed(monkeypatch, client, only):
    only("CLM-1001")
    break_run(monkeypatch, client, "CLM-1001")
    llm = orchestrate("CLM-1001", finish=True)
    drive(llm=llm)
    refused = [m.text for m in llm.prompts[-1] if isinstance(m, ToolMessage)][-1]
    assert refused == "Not finished: CLM-1001 failed and must be tried again."
    assert latest(client)["status"] == "stopped"


def test_a_decision_that_fails_before_payment_is_paid_by_the_next_run(
    monkeypatch, client, only
):
    only("CLM-1001")

    def approve(claim_id):
        client.post(
            f"/api/claims/{claim_id}/decision",
            json={"decision": "approve", "payout": 420, "section": "S", "reason": "R"},
        )

    break_run(monkeypatch, client, "CLM-1001", after=approve)
    llm = orchestrate("CLM-1001", "CLM-1001")
    drive(llm=llm)
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["amount_paid"], claim["failure"]) == (
        "decided",
        0.0,
        None,
    )
    refused = [m.text for m in llm.prompts[-1] if isinstance(m, ToolMessage)][-2]
    assert refused == "CLM-1001 can't be worked: its state is decided"

    subagent(monkeypatch, *decide("CLM-1001", "approve", 420))
    drive()
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["amount_paid"]) == ("decided", 420.0)
    assert claim["earlier_decisions"] == []


def test_a_claim_left_in_progress_is_carried_on_first(monkeypatch, client, only):
    only("CLM-1001")
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "old"})
    subagent(monkeypatch, *decide("CLM-1001", "refer", 0))
    drive()
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["failure"]) == ("decided", None)
    assert claim["thread_id"] == "old"


def test_a_claim_that_cannot_be_found_is_reported(client, only):
    only("CLM-1001")
    llm = orchestrate("CLM-9999")
    drive(llm=llm)
    replies = [m.text for m in llm.prompts[-1] if isinstance(m, ToolMessage)]
    assert replies[-2] == "Refused with status 404: Claim CLM-9999 not found"
    assert replies[-1].startswith("Not finished")
    assert get(client, "CLM-1001")["status"] == "waiting"


def test_the_orchestrator_lists_the_queue_and_saves_todos(client, only):
    only("CLM-1001", "CLM-1002")
    llm = orchestrate("CLM-9999", finish=False)
    drive(llm=llm)
    listing = [m.text for m in llm.prompts[1] if isinstance(m, ToolMessage)][0]
    assert '"claim_id": "CLM-1001"' in listing
    assert '"claim_id": "CLM-1003"' not in listing
    assert latest(client)["todos"] == [{"text": "CLM-9999: work it", "status": "to_do"}]


@pytest.mark.parametrize(("args", "cap"), [([], 0), (["--limit", "5"], 5)])
def test_the_command_line_runs_the_queue(monkeypatch, args, cap):
    runs = []
    monkeypatch.setattr(orchestrator, "run_orchestrator", runs.append)
    cli.main(args)
    assert runs == [cap]


def test_the_command_line_works_one_claim_without_the_orchestrator(monkeypatch, capsys):
    monkeypatch.setattr(
        orchestrator, "run_orchestrator", lambda cap: pytest.fail("no run")
    )
    monkeypatch.setattr(harness, "run_claim", lambda claim_id: f"{claim_id}: refer")
    cli.main(["CLM-1001"])
    assert capsys.readouterr().out == "CLM-1001: refer\n"


def run_row(database, run_id):
    with closing(sqlite3.connect(database)) as db:
        return db.execute(
            "SELECT status, summary FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()


def test_a_run_first_carries_on_stopped_and_signed_off_claims(
    monkeypatch, capsys, client, only, database
):
    only("CLM-1001", "CLM-1002", "CLM-1003")
    subagent(monkeypatch, *decide("CLM-1002", "approve", 1350))
    harness.run_claim_graph("CLM-1002", "t-held")
    client.post("/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-01"})
    client.post("/api/claims/CLM-1003/start", json={"thread_id": "t-stopped"})
    stopped_run = client.post("/api/runs", json={"cap": 5}).json()["run_id"]

    subagent(
        monkeypatch,
        *decide("CLM-1003", "refer", 0),
        *decide("CLM-1001", "refer", 0),
    )
    drive("CLM-1001", cap=1)

    paid = get(client, "CLM-1002")
    assert (paid["status"], paid["amount_paid"]) == ("decided", 1350.0)
    assert paid["thread_id"] == "t-held"
    carried = get(client, "CLM-1003")
    assert (carried["status"], carried["thread_id"]) == ("decided", "t-stopped")
    assert get(client, "CLM-1001")["status"] == "decided"
    run = latest(client)
    assert (run["run_id"], run["status"]) == (stopped_run + 1, "finished")
    assert run_row(database, stopped_run) == (
        "stopped",
        f"Stopped before it finished. Run {run['run_id']} carried on its claims.",
    )
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == [
        "CLM-1002  approve  $1,350.00",
        "CLM-1003  refer  $0.00",
    ]


def test_a_finished_run_is_left_alone(monkeypatch, client, only, database):
    only("CLM-1001")
    monkeypatch.setattr(
        provider,
        "model",
        lambda: StubModel(messages=iter(decide("CLM-1001", "refer", 0))),
    )
    drive("CLM-1001")
    first = latest(client)["run_id"]
    drive()
    assert run_row(database, first) == ("finished", "All done.")
