import sqlite3
from contextlib import closing

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from agent import api, harness, provider
from agent.graph import MAX_MODEL_CALLS
from agent.tests.test_agent import StubModel, call


class StoppingModel(StubModel):
    """A stub model that raises an error on one call, numbered from 1."""

    stop_on: int = 0
    error: BaseException = KeyboardInterrupt()
    calls: int = 0

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls += 1
        if self.calls == self.stop_on:
            raise self.error
        return super()._generate(messages, stop, run_manager, **kwargs)


def decision(kind="approve", payout=420.0):
    return call(
        "record_decision",
        decision=kind,
        payout=payout,
        section="Wording section 3, Trip Delay",
        reason="Covered.",
    )


def model(*messages, **options):
    return StoppingModel(messages=iter(messages), **options)


def get(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def thread(client, claim_id) -> RunnableConfig:
    return {"configurable": {"thread_id": get(client, claim_id)["thread_id"]}}


def sign_off(client, claim_id):
    response = client.post(
        f"/api/claims/{claim_id}/sign-off", json={"handler_id": "HND-01"}
    )
    assert response.status_code == 200


# The pause for a sign-off, and the sign-off picking the claim back up


def test_a_payout_over_the_limit_pauses_for_a_sign_off(client):
    stub = model(call("get_claim"), decision(payout=1350.0), AIMessage("Approved."))
    line = harness.run_claim_graph("CLM-1002", "t-1", stub)
    assert line == "Waiting for a handler's sign-off"

    state = harness.claim_graph(stub).get_state(thread(client, "CLM-1002"))
    assert state.next == ("wait_for_sign_off",)
    assert state.interrupts[0].value == {"claim_id": "CLM-1002", "payout": 1350.0}
    claim = get(client, "CLM-1002")
    assert (claim["status"], claim["payment"]) == ("waiting_for_sign_off", None)
    steps = client.get("/api/claims/CLM-1002/steps").json()
    assert steps[-1]["content"] == "Waiting for a handler's sign-off on the payout"


def test_carrying_on_before_the_sign_off_waits(client):
    stub = model(decision(payout=1350.0), AIMessage("Approved."))
    harness.run_claim_graph("CLM-1002", "t-1", stub)
    assert harness.carry_on_claim("CLM-1002", model()) == (
        "Waiting for a handler's sign-off"
    )
    assert get(client, "CLM-1002")["payment"] is None


def test_a_sign_off_resumes_the_claim_and_pays_it_once(client, agent_calls):
    stub = model(call("get_claim"), decision(payout=1350.0), AIMessage("Approved."))
    harness.run_claim_graph("CLM-1002", "t-1", stub)
    sign_off(client, "CLM-1002")
    assert agent_calls == ["/api/claims/CLM-1002/resume"]
    assert get(client, "CLM-1002")["status"] == "in_progress"

    resumed = model()
    harness.carry_on_claim("CLM-1002", resumed)
    assert resumed.prompts == []
    claim = get(client, "CLM-1002")
    assert claim["status"] == "decided"
    assert claim["payment"]["amount"] == 1350.0
    assert claim["payment"]["signed_off_by"] == "Dana Whitfield"
    assert claim["payment"]["signed_off_at"] == claim["decision"]["signed_off_at"]
    assert claim["thread_id"] == "t-1"

    harness.carry_on_claim("CLM-1002", model())
    assert get(client, "CLM-1002")["amount_paid"] == 1350.0
    steps = client.get("/api/claims/CLM-1002/steps").json()
    assert steps[-1]["content"] == "Paid $1,350.00, signed off by Dana Whitfield"


# A claim stopped partway carries on with the same attempt


def test_stopped_after_the_decision_carries_on_and_pays_once(client):
    stub = model(call("get_claim"), decision(), AIMessage("Done."), stop_on=3)
    with pytest.raises(KeyboardInterrupt):
        harness.run_claim_graph("CLM-1001", "t-1", stub)
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["payment"]) == ("decided", None)

    harness.carry_on_claim("CLM-1001", model(AIMessage("Done.")))
    claim = get(client, "CLM-1001")
    assert claim["thread_id"] == "t-1"
    assert claim["amount_paid"] == 420.0
    assert claim["earlier_decisions"] == []


def test_stopped_before_the_decision_carries_on_from_its_last_step(client):
    stub = model(call("get_claim"), decision(), stop_on=2)
    with pytest.raises(KeyboardInterrupt):
        harness.run_claim_graph("CLM-1001", "t-1", stub)
    assert get(client, "CLM-1001")["status"] == "in_progress"

    later = model(decision(), AIMessage("Done."))
    harness.carry_on_claim("CLM-1001", later)
    first_prompt = later.prompts[0]
    assert [m.name for m in first_prompt if isinstance(m, ToolMessage)] == ["get_claim"]
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["thread_id"], claim["amount_paid"]) == (
        "decided",
        "t-1",
        420.0,
    )


def test_stopped_inside_the_tools_step_decides_once(monkeypatch, client):
    real = api.record_decision
    stops = [KeyboardInterrupt()]

    def record_then_stop(*args):
        result = real(*args)
        if stops:
            raise stops.pop()
        return result

    monkeypatch.setattr(api, "record_decision", record_then_stop)
    with pytest.raises(KeyboardInterrupt):
        harness.run_claim_graph("CLM-1001", "t-1", model(decision()))
    harness.carry_on_claim("CLM-1001", model(AIMessage("Done.")))

    claim = get(client, "CLM-1001")
    assert claim["decision"]["payout"] == 420.0
    assert claim["earlier_decisions"] == []
    assert claim["amount_paid"] == 420.0


def test_the_command_line_carries_on_a_stopped_claim(monkeypatch, client):
    stub = model(call("get_claim"), decision(), stop_on=2)
    monkeypatch.setattr(provider, "model", lambda: stub)
    with pytest.raises(KeyboardInterrupt):
        harness.run_claim("CLM-1001")
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["failure"]) == ("in_progress", None)

    monkeypatch.setattr(
        provider, "model", lambda: model(decision(), AIMessage("CLM-1001: approve"))
    )
    assert harness.run_claim("CLM-1001") == "CLM-1001  approve  $420.00"
    after = get(client, "CLM-1001")
    assert after["thread_id"] == claim["thread_id"]
    assert after["amount_paid"] == 420.0
    assert after["earlier_decisions"] == []


# An error starts afresh, and the limits still hold


def test_an_error_fails_the_claim_and_it_starts_afresh_once(
    monkeypatch, client, database
):
    models = iter(
        [
            model(call("get_claim"), stop_on=2, error=RuntimeError("Boom")),
            model(decision(), AIMessage("Ok")),
        ]
    )
    monkeypatch.setattr(provider, "model", lambda: next(models))
    assert harness.run_claim("CLM-1001") == "CLM-1001  approve  $420.00"
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["amount_paid"]) == ("decided", 420.0)
    assert len({thread for thread, _ in spans(database, "CLM-1001")}) == 2


def test_an_error_twice_leaves_the_claim_for_a_handler(monkeypatch, client):
    monkeypatch.setattr(
        provider,
        "model",
        lambda: model(call("get_claim"), stop_on=2, error=RuntimeError("Boom")),
    )
    assert harness.run_claim("CLM-1001") == (
        "CLM-1001  failed twice, left for a handler: Boom"
    )
    assert get(client, "CLM-1001")["status"] == "needs_handler"


def test_the_agent_stops_after_its_model_calls_are_used_up(monkeypatch, client):
    made = []

    def endless():
        made.append(model(*(call("get_claim") for _ in range(MAX_MODEL_CALLS + 5))))
        return made[-1]

    monkeypatch.setattr(provider, "model", endless)
    assert harness.run_claim("CLM-1001") == (
        f"CLM-1001  failed twice, left for a handler: {harness.CALLS_USED_UP}"
    )
    assert [len(stub.prompts) for stub in made] == [MAX_MODEL_CALLS] * 2
    assert get(client, "CLM-1001")["status"] == "needs_handler"


def test_a_refusal_reaches_the_model_as_a_tool_result(client):
    stub = model(
        call("get_section", document="wording", number=99),
        decision("refer", 0),
        AIMessage("Referred."),
    )
    harness.run_claim_graph("CLM-1001", "t-1", stub)
    refusal = stub.prompts[1][-1]
    assert isinstance(refusal, ToolMessage)
    assert (
        refusal.text == "Refused with status 404: Section 99 of the wording not found"
    )
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert steps[1]["content"] == f"get_section: {refusal.text}"
    assert get(client, "CLM-1001")["payment"] is None


def test_a_bad_tool_call_reaches_the_model(client):
    stub = model(
        call("get_section", document="atlas", number=1),
        decision("refer", 0),
        AIMessage("Referred."),
    )
    harness.run_claim_graph("CLM-1001", "t-1", stub)
    refusal = stub.prompts[1][-1]
    assert isinstance(refusal, ToolMessage)
    assert "atlas" in refusal.text


# Cost and time


def costed(message, cost, tokens=(1000, 50)):
    message.usage_metadata = {
        "input_tokens": tokens[0],
        "output_tokens": tokens[1],
        "total_tokens": sum(tokens),
    }
    message.response_metadata = {
        "model_name": "openai/gpt-6-luna",
        "token_usage": {"cost": cost},
    }
    return message


def calls(database, claim_id):
    with closing(sqlite3.connect(database)) as db:
        return db.execute(
            "SELECT thread_id, run_id, model, input_tokens, output_tokens, cost"
            " FROM model_calls WHERE claim_id = ? ORDER BY call_id",
            (claim_id,),
        ).fetchall()


def spans(database, claim_id):
    with closing(sqlite3.connect(database)) as db:
        return db.execute(
            "SELECT thread_id, finished_at IS NOT NULL FROM work"
            " WHERE claim_id = ? ORDER BY work_id",
            (claim_id,),
        ).fetchall()


def test_each_reply_records_its_tokens_and_cost(client, database):
    stub = model(
        costed(call("get_claim"), 0.002),
        costed(decision(), 0.003, (1500, 80)),
        costed(AIMessage("Done."), 0.001, (1600, 10)),
    )
    harness.run_claim_graph("CLM-1001", "t-1", stub)
    assert calls(database, "CLM-1001") == [
        ("t-1", None, "openai/gpt-6-luna", 1000, 50, 0.002),
        ("t-1", None, "openai/gpt-6-luna", 1500, 80, 0.003),
        ("t-1", None, "openai/gpt-6-luna", 1600, 10, 0.001),
    ]
    claim = get(client, "CLM-1001")
    assert claim["cost"] == 0.006
    assert spans(database, "CLM-1001") == [("t-1", 1)]


def test_a_reply_with_no_usage_records_nothing_paid(database):
    harness.run_claim_graph("CLM-1001", "t-1", model(AIMessage("Nothing.")))
    [(_, _, name, tokens_in, tokens_out, cost)] = calls(database, "CLM-1001")
    assert (tokens_in, tokens_out, cost) == (0, 0, 0.0)
    assert name


def test_a_wait_for_sign_off_is_left_out_of_the_time(client, database):
    stub = model(decision(payout=1350.0), AIMessage("Approved."))
    harness.run_claim_graph("CLM-1002", "t-1", stub)
    sign_off(client, "CLM-1002")
    harness.carry_on_claim("CLM-1002", model())
    assert spans(database, "CLM-1002") == [("t-1", 1), ("t-1", 1)]
    with closing(sqlite3.connect(database)) as db:
        (first_end,), (second_start,) = (
            db.execute(
                "SELECT finished_at FROM work WHERE claim_id = 'CLM-1002'"
                " ORDER BY work_id LIMIT 1"
            ).fetchall(),
            db.execute(
                "SELECT started_at FROM work WHERE claim_id = 'CLM-1002'"
                " ORDER BY work_id DESC LIMIT 1"
            ).fetchall(),
        )
    assert first_end <= second_start


def test_a_failed_run_still_records_its_time(database):
    broken = model(call("get_claim"), stop_on=2, error=RuntimeError("Boom"))
    with pytest.raises(RuntimeError):
        harness.run_claim_graph("CLM-1001", "t-1", broken)
    assert spans(database, "CLM-1001") == [("t-1", 1)]
