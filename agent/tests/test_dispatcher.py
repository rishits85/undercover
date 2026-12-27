import sqlite3
import threading
import time
from contextlib import closing
from typing import Any

import httpx2
import openai
import pytest
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import RetryPolicy

from agent import __main__ as cli
from agent import checkpoints, dispatcher, harness, provider
from agent.tests.test_agent import StubModel, call
from backend import database as tables


def decide(claim_id, decision="refer", payout=0):
    return [
        call("get_claim"),
        call(
            "record_decision",
            decision=decision,
            payout=payout,
            section="Wording section 3, Trip Delay",
            reason="Covered.",
        ),
        AIMessage(content=f"{claim_id}: {decision}"),
    ]


class Scripted(StubModel):
    """A stub claim agent that can raise one error on a chosen call, numbered from 1."""

    errors: dict[int, BaseException] = {}
    calls: int = 0

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls += 1
        if self.calls in self.errors:
            raise self.errors.pop(self.calls)
        return super()._generate(messages, stop, run_manager, **kwargs)


class PerClaim(StubModel):
    """Routes each model call to its own claim's stub, found from the first message."""

    models: dict[str, Scripted] = {}
    lock: Any = None

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        first = next(m for m in messages if isinstance(m, HumanMessage))
        claim_id = first.text.removeprefix("Claim ")
        return self.models[claim_id]._generate(messages, stop, run_manager, **kwargs)


def agents(monkeypatch, scripts):
    """Give each claim its own scripted stub model, and return the stubs."""
    models = {
        claim_id: Scripted(messages=iter(messages), errors=dict(errors))
        for claim_id, (messages, errors) in scripts.items()
    }
    router = PerClaim(messages=iter([]), models=models)
    monkeypatch.setattr(provider, "model", lambda _: router)
    return models


@pytest.fixture(autouse=True)
def quick_retries(monkeypatch):
    monkeypatch.setattr(
        dispatcher,
        "RETRY_POLICY",
        RetryPolicy(
            retry_on=dispatcher.RETRY_POLICY.retry_on,
            max_attempts=3,
            initial_interval=0.01,
            jitter=False,
        ),
    )


def get(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def latest(client):
    return client.get("/api/dispatches/latest").json()


def rate_limited():
    return ModelRateLimitError("429 Too Many Requests")


def out_of_credit():
    response = httpx2.Response(
        402, request=httpx2.Request("POST", "https://openrouter.ai/api/v1/chat")
    )
    return openai.APIStatusError("Insufficient credits", response=response, body=None)


# N at once, and the order


@pytest.mark.parametrize("concurrency", [1, 3, 5])
def test_never_more_than_n_claims_at_once(monkeypatch, client, only, concurrency):
    ids = [f"CLM-10{n:02d}" for n in range(1, 9)]
    only(*ids)
    lock = threading.Lock()
    running = [0]
    most = [0]
    numbers = set()

    def stand_in(claim_id, run_id, agent, run_tag, configuration):
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
            numbers.add(agent)
        time.sleep(0.05)
        with lock:
            running[0] -= 1
        return f"{claim_id}  done"

    monkeypatch.setattr(harness, "run_claim", stand_in)
    dispatcher.run_dispatch(concurrency)
    assert most[0] == concurrency
    assert numbers == set(range(1, concurrency + 1))
    run = latest(client)
    assert (run["concurrency"], run["status"]) == (concurrency, "finished")
    assert len(run["claims"]) == 8


def test_the_order_is_in_progress_then_unpaid_then_oldest_first(client, only):
    only("CLM-1001", "CLM-1002", "CLM-1004", "CLM-1011", "CLM-1018")
    client.post("/api/claims/CLM-1018/start", json={"thread_id": "old"})
    client.post("/api/claims/CLM-1011/start", json={"thread_id": "t"})
    client.post(
        "/api/claims/CLM-1011/decision",
        json={"decision": "approve", "payout": 300, "section": "S", "reason": "R"},
    )
    client.post("/api/claims/CLM-1004/start", json={"thread_id": "t"})
    client.post("/api/claims/CLM-1004/failure", json={"error": "Boom", "counts": True})
    assert dispatcher.claims.claims_to_dispatch() == [
        "CLM-1018",
        "CLM-1011",
        "CLM-1001",
        "CLM-1004",
        "CLM-1002",
    ]


def test_a_dispatch_decides_its_claims_and_summarises_them(monkeypatch, client, only):
    only("CLM-1001", "CLM-1002", "CLM-1003")
    agents(
        monkeypatch,
        {
            "CLM-1001": (decide("CLM-1001", "approve", 420), {}),
            "CLM-1002": (decide("CLM-1002", "approve", 1350), {}),
            "CLM-1003": (decide("CLM-1003", "decline"), {}),
        },
    )
    dispatcher.run_dispatch(3)
    assert get(client, "CLM-1001")["amount_paid"] == 420
    assert get(client, "CLM-1002")["status"] == "waiting_for_sign_off"
    run = latest(client)
    assert run["summary"] == (
        "Worked 3 claims: 2 approved, 1 declined and 0 referred."
        " Waiting for a handler's sign-off: CLM-1002 ($1,350.00)."
    )
    assert {c["claim_id"]: c["agent"] for c in run["claims"]}.keys() == {
        "CLM-1001",
        "CLM-1002",
        "CLM-1003",
    }
    assert all(1 <= c["agent"] <= 3 for c in run["claims"])


# Problems put right


def test_a_rate_limit_carries_on_as_the_same_attempt(monkeypatch, client, only):
    only("CLM-1001")
    models = agents(
        monkeypatch, {"CLM-1001": (decide("CLM-1001"), {2: rate_limited()})}
    )
    dispatcher.run_dispatch(1)
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["decision"]["decision"]) == ("decided", "refer")
    assert claim["earlier_decisions"] == []
    assert claim["failure"] is None
    assert models["CLM-1001"].calls == 4
    with closing(sqlite3.connect(client_db(client))) as db:
        threads = {t for (t,) in db.execute("SELECT thread_id FROM work")}
        failures = db.execute(
            "SELECT failures FROM claims WHERE claim_id = 'CLM-1001'"
        ).fetchone()[0]
    assert len(threads) == 1
    assert failures == 0


def client_db(client):
    return tables.database_path()


def test_a_claim_still_rate_limited_stays_in_progress(monkeypatch, client, only):
    only("CLM-1001", "CLM-1002")
    errors = {n: rate_limited() for n in range(1, 10)}
    agents(
        monkeypatch,
        {
            "CLM-1001": (decide("CLM-1001"), errors),
            "CLM-1002": (decide("CLM-1002", "decline"), {}),
        },
    )
    dispatcher.run_dispatch(2)
    stuck = get(client, "CLM-1001")
    assert (stuck["status"], stuck["failure"]) == ("in_progress", None)
    assert get(client, "CLM-1002")["status"] == "decided"
    run = latest(client)
    assert run["status"] == "finished"
    assert "Still in progress: CLM-1001." in run["summary"]


def test_out_of_credit_leaves_the_claim_in_progress(monkeypatch, client, only):
    only("CLM-1001", "CLM-1002")
    agents(
        monkeypatch,
        {
            "CLM-1001": (decide("CLM-1001"), {1: out_of_credit()}),
            "CLM-1002": (decide("CLM-1002", "decline"), {}),
        },
    )
    dispatcher.run_dispatch(1)
    assert get(client, "CLM-1001")["status"] == "in_progress"
    assert get(client, "CLM-1002")["status"] == "decided"


def test_a_failed_claim_is_tried_once_more_in_the_same_dispatch(
    monkeypatch, client, only
):
    only("CLM-1001")
    models = agents(
        monkeypatch,
        {"CLM-1001": (decide("CLM-1001"), {2: RuntimeError("Boom")})},
    )
    dispatcher.run_dispatch(1)
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["decision"]["decision"]) == ("decided", "refer")
    assert models["CLM-1001"].calls >= 3
    with closing(sqlite3.connect(client_db(client))) as db:
        threads = {t for (t,) in db.execute("SELECT DISTINCT thread_id FROM work")}
    assert len(threads) == 2


def test_a_claim_failing_twice_is_left_for_a_handler(monkeypatch, client, only):
    only("CLM-1001")
    agents(
        monkeypatch,
        {"CLM-1001": ([], {n: RuntimeError("Boom") for n in range(1, 5)})},
    )
    dispatcher.run_dispatch(1)
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["failure"]) == ("needs_handler", "Boom")
    assert "Left for a handler: CLM-1001." in latest(client)["summary"]


def test_a_claim_being_resumed_is_skipped(monkeypatch, client, only):
    only("CLM-1001")
    with harness.working_on("CLM-1001") as free:
        assert free
        assert harness.run_claim("CLM-1001") == (
            "CLM-1001  skipped: the agent is already working it"
        )
    assert get(client, "CLM-1001")["status"] == "waiting"


def test_a_dispatch_that_breaks_is_stopped(monkeypatch, client, only):
    only("CLM-1001")

    def broken(state):
        raise RuntimeError("The backend went away")

    monkeypatch.setattr(dispatcher, "list_claims", broken)
    with pytest.raises(RuntimeError):
        dispatcher.run_dispatch(1)
    assert latest(client)["status"] == "stopped"


# One saver per claim run, the tag, and the command line


def test_each_claim_run_gets_its_own_saver_on_one_pool(monkeypatch):
    pool = object()
    monkeypatch.setattr(checkpoints.Savers, "pool", pool)
    first, second = checkpoints.saver(), checkpoints.saver()
    assert isinstance(first, PostgresSaver)
    assert isinstance(second, PostgresSaver)
    assert first is not second
    assert first.conn is pool
    assert second.conn is pool


def test_the_command_line_works_one_claim(monkeypatch, capsys, client):
    monkeypatch.setattr(
        provider, "model", lambda _: StubModel(messages=iter(decide("CLM-1001")))
    )
    cli.main(["CLM-1001"])
    assert capsys.readouterr().out == "CLM-1001  refer  $0.00\n"


def test_the_command_line_needs_a_claim(capsys):
    cli.main([])
    assert capsys.readouterr().out == cli.USE_THE_DASHBOARD + "\n"


def test_the_command_line_leaves_a_rate_limited_claim_in_progress(
    monkeypatch, capsys, client
):
    stub = Scripted(messages=iter(decide("CLM-1001")), errors={1: rate_limited()})
    monkeypatch.setattr(provider, "model", lambda _: stub)
    cli.main(["CLM-1001"])
    assert "CLM-1001  stays in progress: 429 Too Many Requests" in (
        capsys.readouterr().out
    )
    assert get(client, "CLM-1001")["status"] == "in_progress"
