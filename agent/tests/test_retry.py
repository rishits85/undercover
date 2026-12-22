import httpx2
import openai
import pytest
from langchain_core.messages import AIMessage

from agent import __main__ as cli
from agent import harness, provider
from agent.tests.test_agent import StubModel, call
from agent.tests.test_queue import drive


class FlakyModel(StubModel):
    """A stub model that raises each of its errors in turn, then answers."""

    errors: list[BaseException] = []

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if self.errors:
            raise self.errors.pop(0)
        return super()._generate(messages, stop, run_manager, **kwargs)


def connection_error():
    return openai.APIConnectionError(
        request=httpx2.Request("POST", "http://localhost:11434/v1/chat/completions")
    )


def openrouter_error(status, retry_after=None):
    headers = {} if retry_after is None else {"retry-after": retry_after}
    response = httpx2.Response(
        status,
        headers=headers,
        request=httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )
    kind = openai.RateLimitError if status == 429 else openai.APIStatusError
    return kind("Provider says no", response=response, body=None)


def refer(claim_id):
    return [
        call(
            "record_decision",
            decision="refer",
            payout=0,
            section="Section 5",
            reason="Needs a person.",
        ),
        AIMessage(content="Referred."),
    ]


@pytest.fixture
def waits(monkeypatch):
    """Record each wait instead of waiting."""
    waited = []
    monkeypatch.setattr(harness, "sleep", waited.append)
    return waited


def use(monkeypatch, model):
    monkeypatch.setattr(provider, "model", lambda: model)
    return model


def get(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def fail(client, claim_id):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": "old"})
    client.post(
        f"/api/claims/{claim_id}/failure",
        json={"error": "Earlier failure", "counts": True},
    )


# Phase 2: the queue picks up failed claims


def test_a_failed_run_is_recorded_and_the_queue_moves_on(
    monkeypatch, capsys, client, only
):
    only("CLM-1001", "CLM-1002")
    use(
        monkeypatch,
        FlakyModel(messages=iter(refer("CLM-1002")), errors=[ValueError("Bad JSON")]),
    )
    drive("CLM-1001", "CLM-1002", finish=False)
    assert capsys.readouterr().out.splitlines()[:3] == [
        "CLM-1001  failed: Bad JSON",
        "CLM-1002  refer  $0.00",
        "Worked 2 claims: 1 failed, 1 refer",
    ]
    claim = get(client, "CLM-1001")
    assert claim["status"] == "failed"
    assert claim["failure"] == "Bad JSON"


def test_a_run_without_a_decision_is_failed(monkeypatch, capsys, client, only):
    only("CLM-1001")
    use(monkeypatch, StubModel(messages=iter([AIMessage(content="Hmm.")])))
    drive("CLM-1001", finish=False)
    assert (
        "CLM-1001  failed: The agent finished without a decision"
        in capsys.readouterr().out
    )
    claim = get(client, "CLM-1001")
    assert claim["status"] == "failed"
    assert claim["failure"] == "The agent finished without a decision"


def test_the_queue_works_failed_and_waiting_claims_in_order(
    monkeypatch, capsys, client, only
):
    only("CLM-1001", "CLM-1002", "CLM-1003")
    fail(client, "CLM-1002")
    use(
        monkeypatch,
        StubModel(
            messages=iter(refer("CLM-1001") + refer("CLM-1002") + refer("CLM-1003"))
        ),
    )
    drive("CLM-1001", "CLM-1002", "CLM-1003")
    assert capsys.readouterr().out.splitlines() == [
        "CLM-1001  refer  $0.00",
        "CLM-1002  refer  $0.00",
        "CLM-1003  refer  $0.00",
        "Worked 3 claims: 3 refer",
        "All done.",
    ]
    claim = get(client, "CLM-1002")
    assert claim["status"] == "decided"
    assert claim["failure"] is None


def test_the_queue_leaves_other_claims_alone(monkeypatch, client, only):
    only("CLM-1001", "CLM-1002", "CLM-1003")
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "t"})
    client.post("/api/claims/CLM-1002/start", json={"thread_id": "t"})
    client.post(
        "/api/claims/CLM-1002/decision",
        json={"decision": "approve", "payout": 1350, "section": "S", "reason": "R"},
    )
    worked = []
    monkeypatch.setattr(harness, "run_claim", worked.append)
    drive("CLM-1001", "CLM-1002", "CLM-1003")
    assert worked == ["CLM-1001", "CLM-1003"]


def test_the_command_line_retries_one_failed_claim(monkeypatch, capsys, client):
    fail(client, "CLM-1002")
    use(monkeypatch, StubModel(messages=iter(refer("CLM-1002"))))
    cli.main(["CLM-1002"])
    assert capsys.readouterr().out == "Referred.\n"
    assert get(client, "CLM-1002")["status"] == "decided"


def test_ctrl_c_leaves_the_claim_to_carry_on_and_stops(
    monkeypatch, capsys, client, only
):
    only("CLM-1001", "CLM-1002")
    use(monkeypatch, FlakyModel(messages=iter([]), errors=[KeyboardInterrupt()]))
    with pytest.raises(KeyboardInterrupt):
        drive("CLM-1001", "CLM-1002")
    claim = get(client, "CLM-1001")
    assert (claim["status"], claim["failure"]) == ("in_progress", None)
    assert get(client, "CLM-1002")["status"] == "waiting"
    assert client.get("/api/runs/latest").json()["status"] == "stopped"


# Phase 3: waiting on 429 and stopping on 402


def test_a_rate_limit_is_waited_out(monkeypatch, capsys, client, only, waits):
    only("CLM-1001")
    use(
        monkeypatch,
        FlakyModel(
            messages=iter(refer("CLM-1001")),
            errors=[openrouter_error(429), openrouter_error(429)],
        ),
    )
    drive("CLM-1001")
    assert waits == [30, 60]
    assert capsys.readouterr().out.splitlines() == [
        "CLM-1001  rate limited, retrying in 30s (retry 1 of 5)",
        "CLM-1001  rate limited, retrying in 60s (retry 2 of 5)",
        "CLM-1001  refer  $0.00",
        "Worked 1 claims: 1 refer",
        "All done.",
    ]
    assert get(client, "CLM-1001")["status"] == "decided"


@pytest.mark.parametrize(
    ("retry_after", "wait"), [("5", 5), ("9999", 480), ("soon", 30)]
)
def test_retry_after_sets_the_wait(monkeypatch, only, waits, retry_after, wait):
    only("CLM-1001")
    use(
        monkeypatch,
        FlakyModel(
            messages=iter(refer("CLM-1001")),
            errors=[openrouter_error(429, retry_after)],
        ),
    )
    drive("CLM-1001")
    assert waits == [wait]


def test_a_rate_limit_that_lasts_stops_the_batch(
    monkeypatch, capsys, client, only, waits
):
    only("CLM-1001", "CLM-1002")
    use(
        monkeypatch,
        FlakyModel(messages=iter([]), errors=[openrouter_error(429)] * 6),
    )
    drive("CLM-1001", "CLM-1002")
    assert waits == [30, 60, 120, 240, 480]
    assert capsys.readouterr().out.splitlines()[-2:] == [
        "Rate limited by OpenRouter: stopped at CLM-1001."
        " Run again later to pick up from there.",
        "Worked 1 claims: 1 failed",
    ]
    claim = get(client, "CLM-1001")
    assert claim["status"] == "failed"
    assert claim["failure"] == "429: Provider says no"
    assert get(client, "CLM-1002")["status"] == "waiting"
    stopped = client.get("/api/runs/latest").json()
    assert stopped["status"] == "stopped"
    assert not any(
        c["status"] == "in_progress" for c in client.get("/api/claims").json()
    )


def test_out_of_credit_stops_at_once(monkeypatch, capsys, client, only, waits):
    only("CLM-1001", "CLM-1002")
    use(monkeypatch, FlakyModel(messages=iter([]), errors=[openrouter_error(402)]))
    drive("CLM-1001", "CLM-1002")
    assert waits == []
    assert capsys.readouterr().out.splitlines() == [
        "Out of OpenRouter credit: stopped at CLM-1001. Top up, then run again.",
        "Worked 1 claims: 1 failed",
    ]
    assert get(client, "CLM-1001")["failure"] == "402: Provider says no"
    assert get(client, "CLM-1002")["status"] == "waiting"
    stopped = client.get("/api/runs/latest").json()
    assert stopped["status"] == "stopped"
    assert not any(
        c["status"] == "in_progress" for c in client.get("/api/claims").json()
    )


def test_out_of_credit_on_the_command_line(monkeypatch, capsys, only):
    only("CLM-1001")
    use(monkeypatch, FlakyModel(messages=iter([]), errors=[openrouter_error(402)]))
    cli.main(["CLM-1001"])
    assert capsys.readouterr().out == (
        "Out of OpenRouter credit: stopped at CLM-1001. Top up, then run again.\n"
    )


def test_other_provider_errors_fail_the_claim_and_move_on(
    monkeypatch, capsys, client, only
):
    only("CLM-1001")
    use(monkeypatch, FlakyModel(messages=iter([]), errors=[openrouter_error(500)]))
    drive("CLM-1001")
    assert "CLM-1001  failed: 500: Provider says no" in capsys.readouterr().out
    assert get(client, "CLM-1001")["status"] == "failed"


def test_each_retry_is_a_new_run(monkeypatch, only, waits):
    only("CLM-1001")
    use(
        monkeypatch,
        FlakyModel(
            messages=iter(refer("CLM-1001")),
            errors=[openrouter_error(429), openrouter_error(429)],
        ),
    )
    real_run = harness.run_claim_graph
    threads = []

    def run(claim_id, thread_id):
        threads.append(thread_id)
        return real_run(claim_id, thread_id)

    monkeypatch.setattr(harness, "run_claim_graph", run)
    drive("CLM-1001")
    assert len(threads) == 3
    assert len(set(threads)) == 3


# Other providers


def test_out_of_credit_names_the_provider(monkeypatch, capsys, only):
    monkeypatch.setenv("MODEL_PROVIDER", "cerebras")
    only("CLM-1001")
    use(monkeypatch, FlakyModel(messages=iter([]), errors=[openrouter_error(402)]))
    cli.main(["CLM-1001"])
    assert capsys.readouterr().out == (
        "Out of Cerebras credit: stopped at CLM-1001. Top up, then run again.\n"
    )


def test_a_lasting_rate_limit_names_the_provider(monkeypatch, capsys, only, waits):
    monkeypatch.setenv("MODEL_PROVIDER", "cerebras")
    only("CLM-1001")
    use(monkeypatch, FlakyModel(messages=iter([]), errors=[openrouter_error(429)] * 6))
    cli.main(["CLM-1001"])
    assert capsys.readouterr().out.splitlines()[-1] == (
        "Rate limited by Cerebras: stopped at CLM-1001."
        " Run again later to pick up from there."
    )


UNREACHABLE = (
    "Can't reach Ollama at http://localhost:11434/v1:"
    " stopped at CLM-1001. Is it running?"
)


def test_an_unreachable_provider_stops_the_batch(monkeypatch, capsys, client, only):
    monkeypatch.setenv("MODEL_PROVIDER", "ollama")
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    only("CLM-1001", "CLM-1002")
    use(monkeypatch, FlakyModel(messages=iter([]), errors=[connection_error()]))
    drive("CLM-1001", "CLM-1002")
    assert capsys.readouterr().out.splitlines() == [
        UNREACHABLE,
        "Worked 1 claims: 1 failed",
    ]
    claim = get(client, "CLM-1001")
    assert claim["status"] == "failed"
    assert claim["failure"] == "Connection error."
    assert get(client, "CLM-1002")["status"] == "waiting"
    stopped = client.get("/api/runs/latest").json()
    assert stopped["status"] == "stopped"
    assert not any(
        c["status"] == "in_progress" for c in client.get("/api/claims").json()
    )


def test_an_unreachable_provider_on_the_command_line(monkeypatch, capsys, only):
    monkeypatch.setenv("MODEL_PROVIDER", "ollama")
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    only("CLM-1001")
    use(monkeypatch, FlakyModel(messages=iter([]), errors=[connection_error()]))
    cli.main(["CLM-1001"])
    assert capsys.readouterr().out == UNREACHABLE + "\n"


def test_an_error_in_the_orchestrator_itself_stops_the_run(capsys, client, only):
    only("CLM-1001")
    drive(llm=FlakyModel(messages=iter([]), errors=[ValueError("Bad JSON")]))
    assert capsys.readouterr().out.splitlines() == [
        "The run stopped: Bad JSON",
        "Worked 0 claims: none to work",
    ]
    run = client.get("/api/runs/latest").json()
    assert (run["status"], run["summary"]) == ("stopped", "The run stopped: Bad JSON")
    assert get(client, "CLM-1001")["status"] == "waiting"
