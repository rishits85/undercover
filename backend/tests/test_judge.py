import time

import pytest

from backend import judge
from backend.tests.conftest import jev_answer
from backend.tests.test_evaluations import decide, evaluate


def played_out(client, decided=("1007", "1015", "1017", "1020")):
    """A tiny evaluation whose copies are decided, all but CLM-1021, then finished."""
    run = evaluate(client, tiny=True)
    run_id = run["run_id"]
    copies = {c["claim_id"][-4:]: c["claim_id"] for c in run["claims"]}
    for number in decided:
        decide(client, run_id, copies[number], "approve", 50)
    client.post(f"/api/runs/{run_id}/finish", json={"status": "finished"})
    evaluation = client.get(f"/api/evaluations/{run_id}").json()
    return evaluation, {row["copy_of"][-4:]: row for row in evaluation["claims"]}


def test_the_letter_is_the_most_likely_level_not_the_score_rounded(client, jev):
    # A score of 1.6 rounds to B, but C is the most likely level
    jev.answer = lambda state: jev_answer(
        probabilities=(0.1, 0.45, 0.2, 0.25), score=1.6
    )
    _, rows = played_out(client)
    assert (rows["1007"]["grade"], rows["1007"]["letter"]) == (1.6, "C")
    assert rows["1007"]["same_grounds"] == 0.9
    assert rows["1007"]["same_section"] == 0.3


def test_the_judge_compares_the_agent_with_the_handler(client, jev):
    played_out(client)
    call = jev.calls[0]
    assert call["model"] == "typesafe/jev-1.13"
    assert set(call["questions"]) == {"grade", "same_grounds", "same_section"}
    handler, agent = call["state"]["handler"], call["state"]["agent"]
    assert set(handler) == {"decision", "reason", "reference"}
    assert handler["reason"]
    assert handler["reference"]
    assert agent == {"decision": "approve", "rationale": "Why. (S)"}


def test_an_undecided_claim_is_an_f_without_asking(client, jev):
    evaluation, rows = played_out(client)
    assert (rows["1021"]["grade"], rows["1021"]["letter"]) == (0.0, "F")
    assert len(jev.calls) == 4
    assert evaluation["measures"]["grade"] == round((2.05 * 4 + 0) / 5, 3)


def test_a_claim_the_judge_couldnt_grade_is_left_out_of_the_average(client, jev):
    def answer(state):
        if state["agent"]["decision"] == "approve" and len(jev.calls) == 1:
            raise TimeoutError("The judge took too long")
        return jev_answer()

    jev.answer = answer
    evaluation, rows = played_out(client)
    ungraded = [row for row in rows.values() if row["grade"] is None]
    assert len(ungraded) == 1
    assert ungraded[0]["letter"] is None
    assert evaluation["measures"]["grade"] == round((2.05 * 3 + 0) / 4, 3)


def test_with_no_graded_claim_there_is_no_grade(client, jev):
    def fail(state):
        raise RuntimeError("Unavailable")

    jev.answer = fail
    evaluation, _ = played_out(client, decided=("1007", "1015", "1017", "1020", "1021"))
    assert {row["grade"] for row in evaluation["claims"]} == {None}
    assert evaluation["measures"]["grade"] is None


def test_the_judges_cost_is_kept_apart_from_the_agents(client):
    evaluation, _ = played_out(client)
    assert evaluation["judge_cost"] == pytest.approx(4 * 0.00002)
    assert evaluation["measures"]["cost_per_claim"] == pytest.approx(4 * 0.01 / 5)
    assert evaluation["run"]["cost"] == pytest.approx(0.04)


def test_with_model_name_the_judge_isnt_called(client, jev, monkeypatch):
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    evaluation, _ = played_out(client)
    assert jev.calls == []
    assert evaluation["measures"]["grade"] is None
    assert evaluation["judge_cost"] == 0
    assert {row["letter"] for row in evaluation["claims"]} == {None}


def test_the_claims_are_graded_in_parallel(client, jev):
    def slow(state):
        time.sleep(0.5)
        return jev_answer()

    jev.answer = slow
    started = time.monotonic()
    played_out(client, decided=("1007", "1015", "1017", "1020", "1021"))
    assert time.monotonic() - started < 1.5
    assert len(jev.calls) == 5


def test_the_call_goes_to_the_origin_once_with_no_retries(client, jev, monkeypatch):
    judge.origin.cache_clear()
    monkeypatch.setenv("OPENROUTER_URL", "http://127.0.0.1:8004/")
    played_out(client, decided=("1007",))
    judge.origin.cache_clear()
    [call] = jev.calls
    assert call["server_url"] == "http://127.0.0.1:8004"
    assert call["timeout_ms"] == 10_000
    assert call["retries"].strategy == "none"


def test_the_default_origin_is_openrouter(monkeypatch):
    judge.origin.cache_clear()
    monkeypatch.delenv("OPENROUTER_URL", raising=False)
    assert judge.origin() == "https://openrouter.ai"
    judge.origin.cache_clear()


def test_a_dispatch_isnt_graded(client, jev):
    body = {"version": 1, "concurrency": 3, "model": "m", "reasoning_effort": "low"}
    run_id = client.post("/api/dispatches", json=body).json()["run_id"]
    client.post(f"/api/runs/{run_id}/finish", json={"status": "finished"})
    assert jev.calls == []
