import sqlite3
from contextlib import closing

from langchain_core.messages import AIMessage, ToolMessage

from agent import harness
from agent.tests.test_agent import StubModel, call
from agent.tests.test_queue import drive

FEEDBACK = "I called the airline: the delay was 9 hours, not 5."


def work(claim_id, decision, payout, *extra):
    return StubModel(
        messages=iter(
            [
                call("get_claim"),
                call(
                    "record_decision",
                    decision=decision,
                    payout=payout,
                    section="Section 3, Trip Delay",
                    reason="Covered.",
                ),
                *extra,
                AIMessage(content="Done."),
            ]
        )
    )


def send_back(client, claim_id):
    response = client.post(
        f"/api/claims/{claim_id}/rerun",
        json={"handler_id": "HND-03", "feedback": FEEDBACK},
    )
    assert response.status_code == 200


def tool_messages(stub, name):
    return [
        message.text
        for prompt in stub.prompts
        for message in prompt
        if isinstance(message, ToolMessage) and message.name == name
    ]


def test_instructions_explain_feedback(client):
    text = client.get("/api/instructions").json()["claim"]
    assert "## Feedback from a handler" in text


def test_the_agent_reads_the_feedback_on_a_rerun(client):
    harness.run_claim_agent("CLM-1001", "run-1", work("CLM-1001", "refer", 0))
    send_back(client, "CLM-1001")
    stub = work(
        "CLM-1001",
        "approve",
        420.0,
        call("pay_claim", amount=420.0),
    )
    harness.run_claim_agent("CLM-1001", "run-2", stub)

    assert FEEDBACK in tool_messages(stub, "get_claim")[0]
    claim = client.get("/api/claims/CLM-1001").json()
    assert claim["status"] == "decided"
    assert claim["thread_id"] == "run-2"
    assert claim["decision"]["decision"] == "approve"
    assert claim["earlier_decisions"][0]["decision"] == "refer"
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert {s["thread_id"] for s in steps} == {"run-1", "run-2"}


def test_a_rerun_pays_the_top_up(client):
    pay = call("pay_claim", amount=420.0)
    harness.run_claim_agent(
        "CLM-1001", "run-1", work("CLM-1001", "approve", 420.0, pay)
    )
    send_back(client, "CLM-1001")
    top_up = call("pay_claim", amount=80.0)
    harness.run_claim_agent(
        "CLM-1001", "run-2", work("CLM-1001", "approve", 500.0, top_up)
    )

    claim = client.get("/api/claims/CLM-1001").json()
    assert claim["status"] == "decided"
    assert claim["payment"]["amount"] == 80.0
    assert claim["amount_paid"] == 500.0


def test_a_rerun_with_nothing_left_to_pay_finishes(client):
    pay = call("pay_claim", amount=420.0)
    harness.run_claim_agent(
        "CLM-1001", "run-1", work("CLM-1001", "approve", 420.0, pay)
    )
    send_back(client, "CLM-1001")
    stub = work("CLM-1001", "approve", 420.0, pay)
    assert harness.run_claim_agent("CLM-1001", "run-2", stub) == "Done."

    [refusal] = tool_messages(stub, "pay_claim")
    assert "already been paid $420.00" in refusal
    claim = client.get("/api/claims/CLM-1001").json()
    assert claim["status"] == "decided"
    assert claim["payment"] is None
    assert claim["amount_paid"] == 420.0


def test_the_queue_picks_up_a_claim_sent_back(monkeypatch, client, database):
    harness.run_claim_agent("CLM-1001", "run-1", work("CLM-1001", "refer", 0))
    send_back(client, "CLM-1001")
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE claims SET status = 'decided' WHERE claim_id != 'CLM-1001'")
    real_run = harness.run_claim_agent
    worked = []

    def run(claim_id, thread_id):
        worked.append(claim_id)
        return real_run(claim_id, thread_id, work(claim_id, "refer", 0))

    monkeypatch.setattr(harness, "run_claim_agent", run)
    drive("CLM-1001")
    assert worked == ["CLM-1001"]
    assert client.get("/api/claims/CLM-1001").json()["status"] == "decided"
