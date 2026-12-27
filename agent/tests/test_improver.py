import sqlite3
from contextlib import closing

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from agent import api, improver, provider, tracing
from agent.tests.test_agent import StubModel, call
from backend.database import CLAIM_INSTRUCTIONS
from backend.tests.conftest import change_settings
from backend.tests.test_rounds import play

RULE = "Refer a claim when a required document is missing.\n"
CHANGE = {
    "instructions": CLAIM_INSTRUCTIONS.read_text(encoding="utf-8") + RULE,
    "model": "openai/gpt-6-luna",
    "reasoning_effort": "low",
    "reason": "Fewer wrongful approvals",
}
RECIPE = {"recipe": "1. Call read_results.\n2. Propose one rule.", "reason": "Simpler"}
DANA = "Dana Whitfield"


class Improver(StubModel):
    """A stub improver, keeping the settings its tools were bound with."""

    bound: list[dict] = []

    def bind_tools(self, tools, **kwargs):
        self.bound.append(kwargs)
        return self


def improver_script(*messages):
    return Improver(messages=iter(messages), prompts=[], bound=[])


def a_whole_round():
    return improver_script(
        call("read_results"),
        call("propose_change", **CHANGE),
        call("run_evaluation"),
        call("propose_recipe", **RECIPE),
        AIMessage("The round is done."),
    )


@pytest.fixture
def evaluations(monkeypatch, client, database):
    """Stand in for the dispatcher: play each evaluation out through the backend.

    Version 1 gets 15 held-out claims right, and any later version 19.
    """
    played = []

    def run_evaluation(labelled_set, version, round_dict):
        right = 15 if version == 1 else 19
        played.append((labelled_set, version))
        play(
            client,
            database,
            labelled_set=labelled_set,
            round_id=round_dict["round_id"],
            version=version,
            right=20 if labelled_set == "evaluation" else right,
        )

    monkeypatch.setattr(improver, "run_evaluation", run_evaluation)
    return played


def the_round(client, round_id):
    return client.get(f"/api/rounds/{round_id}").json()


def waiting(client, round_id):
    [proposal] = [
        p for p in the_round(client, round_id)["proposals"] if p["status"] == "waiting"
    ]
    return proposal


def approve(client, round_id, llm):
    return improver.resume_round(
        waiting(client, round_id)["proposal_id"], "approve", "", DANA, llm
    )


def test_a_round_runs_its_first_evaluations_then_waits_for_a_handler(
    client, evaluations
):
    llm = a_whole_round()
    round_id = improver.run_round(DANA, llm)
    assert evaluations == [("evaluation", 1), ("held_out", 1), ("held_out", 1)]
    found = the_round(client, round_id)
    assert found["stage"] == "waiting_for_change"
    proposal = waiting(client, round_id)
    assert proposal["kind"] == "change"
    assert [line["text"] for line in proposal["diff"] if line["kind"] == "added"] == [
        RULE.strip()
    ]
    assert client.get("/api/configuration/versions").json()[0]["version"] == 1
    assert found["started_by"] == DANA


def test_an_approved_change_is_tried_kept_and_the_recipe_waits(client, evaluations):
    llm = a_whole_round()
    round_id = improver.run_round(DANA, llm)
    approve(client, round_id, llm)
    assert evaluations[3:] == [("evaluation", 2), ("held_out", 2), ("held_out", 2)]
    found = the_round(client, round_id)
    assert (found["version_tried"], found["verdict"]) == (2, "kept")
    assert found["why"] == "accuracy improved"
    assert found["stage"] == "waiting_for_recipe"
    assert client.get("/api/configuration").json()["version"] == 2
    trial = [m for m in llm.prompts[-1] if isinstance(m, ToolMessage)][-1]
    assert trial.text.startswith("Kept version 2: accuracy improved.")

    approve(client, round_id, llm)
    found = the_round(client, round_id)
    assert found["stage"] == "finished"
    assert [r["version"] for r in client.get("/api/recipes").json()] == [2, 1]
    assert [p["status"] for p in found["proposals"]] == ["approved", "approved"]
    assert [p["decided_by"] for p in found["proposals"]] == [DANA, DANA]


def test_the_next_round_skips_the_first_evaluations(client, evaluations):
    llm = a_whole_round()
    first = improver.run_round(DANA, llm)
    approve(client, first, llm)
    approve(client, first, llm)
    played = len(evaluations)
    second = improver.run_round(
        DANA, improver_script(AIMessage("No change this time."))
    )
    assert len(evaluations) == played
    found = the_round(client, second)
    assert (found["base_version"], found["stage"], found["version_tried"]) == (
        2,
        "finished",
        None,
    )


def test_a_rejections_reason_reaches_the_improver(client, evaluations):
    llm = improver_script(
        call("read_results"),
        call("propose_change", **CHANGE),
        call("propose_change", **CHANGE | {"reason": "A narrower rule"}),
    )
    round_id = improver.run_round(DANA, llm)
    proposal_id = waiting(client, round_id)["proposal_id"]
    improver.resume_round(proposal_id, "reject", "Too broad a rule", DANA, llm)
    rejected = [m for m in llm.prompts[-1] if isinstance(m, ToolMessage)][-1]
    assert "Too broad a rule" in rejected.text
    proposals = the_round(client, round_id)["proposals"]
    assert [(p["status"], p["message"]) for p in proposals] == [
        ("rejected", "Too broad a rule"),
        ("waiting", None),
    ]
    assert client.get("/api/configuration/versions").json()[0]["version"] == 1


def test_a_proposal_outside_the_models_allowed_goes_back_without_a_handler(
    client, evaluations
):
    llm = improver_script(
        call("read_results"),
        call(
            "propose_change",
            **CHANGE | {"model": "acme/huge", "reasoning_effort": "max"},
        ),
        call("propose_change", **CHANGE),
    )
    round_id = improver.run_round(DANA, llm)
    refused = [m for m in llm.prompts[-1] if isinstance(m, ToolMessage)][-1]
    assert "acme/huge at max isn't allowed" in refused.text
    proposals = the_round(client, round_id)["proposals"]
    assert [(p["status"], p["decided_by"]) for p in proposals] == [
        ("refused", "Improver"),
        ("waiting", None),
    ]


def test_an_improver_that_proposes_nothing_finishes_with_no_version_tried(
    client, evaluations
):
    round_id = improver.run_round(
        DANA, improver_script(AIMessage("Nothing to change."))
    )
    found = the_round(client, round_id)
    assert (found["stage"], found["version_tried"], found["verdict"]) == (
        "finished",
        None,
        None,
    )


def test_a_round_stopped_while_it_evaluates_starts_nothing_more(
    monkeypatch, client, evaluations
):
    llm = a_whole_round()
    round_id = improver.run_round(DANA, llm)
    played = []

    def stop_after_the_first(labelled_set, version, round_dict):
        played.append(labelled_set)
        client.post(f"/api/rounds/{round_id}/stop")

    monkeypatch.setattr(improver, "run_evaluation", stop_after_the_first)
    with pytest.raises(api.BackendError, match="has stopped"):
        approve(client, round_id, llm)
    assert played == ["evaluation"]
    found = the_round(client, round_id)
    assert (found["stage"], found["stopped_by"]) == ("stopped", DANA)
    versions = client.get("/api/configuration/versions").json()
    assert [(v["version"], v["status"]) for v in versions] == [
        (2, "stopped"),
        (1, "kept"),
    ]
    assert client.get("/api/configuration").json()["version"] == 1


def test_a_round_the_improver_cant_carry_on_is_stopped_with_why(
    monkeypatch, client, evaluations
):
    class Broken(StubModel):
        def _generate(self, *args, **kwargs):
            raise RuntimeError("The provider is down")

    with pytest.raises(RuntimeError):
        improver.run_round(DANA, Broken(messages=iter([])))
    [found] = client.get("/api/rounds").json()
    assert (found["stage"], found["stopped_by"], found["why"]) == (
        "stopped",
        "Improver",
        "The provider is down",
    )


def test_a_waiting_round_resumes_from_its_saved_progress(client, evaluations, saver):
    llm = a_whole_round()
    round_id = improver.run_round(DANA, llm)
    thread = the_round(client, round_id)["thread_id"]
    assert saver.get_tuple({"configurable": {"thread_id": thread}}) is not None
    # A restart stops a round at work, but this one waits for a handler
    assert client.post("/api/rounds/stop-working").json() == []
    approve(client, round_id, llm)
    assert the_round(client, round_id)["stage"] == "waiting_for_recipe"


def test_an_unaffordable_trial_is_refused_and_rolled_back(
    client, evaluations, monkeypatch
):
    llm = a_whole_round()
    round_id = improver.run_round(DANA, llm)

    def refused(labelled_set, version, round_dict):
        raise api.BackendError(409, "Refused: the evaluation could cost about $0.30")

    monkeypatch.setattr(improver, "run_evaluation", refused)
    approve(client, round_id, llm)
    found = the_round(client, round_id)
    assert (found["verdict"], found["why"]) == (
        "rolled_back",
        "its evaluations didn't all finish",
    )
    trial = [m for m in llm.prompts[-1] if isinstance(m, ToolMessage)][-1]
    assert trial.text.startswith("409: Refused: the evaluation could cost about $0.30.")


def test_the_improver_makes_one_tool_call_at_a_time_and_is_capped(client, evaluations):
    llm = a_whole_round()
    improver.run_round(DANA, llm)
    assert llm.bound
    assert all(kwargs.get("parallel_tool_calls") is False for kwargs in llm.bound)
    nodes = list(improver.build_improver("Instructions", llm).nodes)
    assert any(node.startswith("ModelCallLimitMiddleware") for node in nodes)
    assert any(node.startswith("HumanInTheLoopMiddleware") for node in nodes)
    assert improver.MAX_MODEL_CALLS == 30


def test_each_improver_reply_is_recorded_with_its_round(client, database, evaluations):
    llm = a_whole_round()
    round_id = improver.run_round(DANA, llm)
    with closing(sqlite3.connect(database)) as db:
        recorded = db.execute(
            "SELECT round_id, model FROM improver_calls ORDER BY call_id"
        ).fetchall()
    # The two replies before the pause: read_results, then propose_change
    assert [r[0] for r in recorded] == [round_id, round_id]


def test_the_improvers_instructions_wrap_its_recipe(client):
    round_id = client.post("/api/rounds", json={"started_by": DANA}).json()["round_id"]
    text = client.get(f"/api/rounds/{round_id}/instructions").json()["instructions"]
    assert text.startswith("# UnderCover Improver")
    assert "1. Call read_results" in text
    assert "never names a claim" in text
    assert "{recipe}" not in text


def test_the_improver_model_is_luna_at_medium(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    llm = provider.improver_model()
    assert (llm.model_name, llm.reasoning_effort) == ("openai/gpt-6-luna", "medium")
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    llm = provider.improver_model()
    assert (llm.model_name, llm.reasoning_effort) == ("openrouter/free", None)


def test_a_rounds_work_is_one_langfuse_session(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    monkeypatch.setattr(tracing, "handler", lambda: "handler")
    config = tracing.improver_trace_config(3, "2026-12-27T10:00:00+00:00")
    assert config.get("metadata") == {
        "langfuse_session_id": "Improvement round 3 2026-12-27T10:00:00+00:00",
        "langfuse_tags": ["round-3"],
    }
    assert config.get("run_name") == "Improver round 3"
    claim = tracing.trace_config("CLM-301001", "t-1", "evaluation-3 round-2")
    assert (claim.get("metadata") or {})["langfuse_tags"] == ["evaluation-3", "round-2"]


def test_a_trial_with_the_real_dispatcher(monkeypatch, client):
    """The trial's evaluations go through the dispatcher, each a whole set."""
    change_settings(client, improver_concurrency=5)

    class Referrer(StubModel):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            done = any(isinstance(m, ToolMessage) for m in messages)
            reply = (
                AIMessage("Referred.")
                if done
                else call(
                    "record_decision",
                    decision="refer",
                    payout=0,
                    section="Section 1",
                    reason="A colleague should look.",
                )
            )
            return ChatResult(generations=[ChatGeneration(message=reply)])

    monkeypatch.setattr(provider, "model", lambda _: Referrer(messages=iter([])))
    llm = a_whole_round()
    round_id = improver.run_round(DANA, llm)
    found = the_round(client, round_id)
    assert len(found["evaluations"]) == 3
    runs = [client.get(f"/api/runs/{run}").json() for run in found["evaluations"]]
    assert [(r["labelled_set"], r["tiny"], len(r["claims"])) for r in runs] == [
        ("evaluation", False, 25),
        ("held_out", False, 25),
        ("held_out", False, 25),
    ]
    assert {r["concurrency"] for r in runs} == {5}
    assert {r["round_id"] for r in runs} == {round_id}
    assert found["stage"] == "waiting_for_change"
