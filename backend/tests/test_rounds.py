import json
import sqlite3
from contextlib import closing

import pytest

from backend.database import CLAIM_INSTRUCTIONS
from backend.tests.conftest import MARCUS, change_settings, signed_in

WRONG = {
    "approve": ("decline", 0.0),
    "decline": ("refer", 0.0),
    "refer": ("approve", 100.0),
}
CHANGE = {
    "instructions": CLAIM_INSTRUCTIONS.read_text(encoding="utf-8")
    + "Refer a claim when a required document is missing.\n",
    "model": "openai/gpt-6-luna",
    "reasoning_effort": "low",
    "reason": "Fewer wrongful approvals",
}


def start_round(client):
    response = client.post("/api/rounds", json={"started_by": "Dana Whitfield"})
    assert response.status_code == 200, response.text
    return response.json()


def answers(database, labelled_set):
    with closing(sqlite3.connect(database)) as db:
        rows = db.execute(
            "SELECT claim_id, decision, payout FROM answer_key WHERE labelled_set = ?",
            (labelled_set,),
        ).fetchall()
    return {claim_id: (decision, payout) for claim_id, decision, payout in rows}


def play(  # noqa: PLR0913  a whole evaluation, played out as the agent would
    client,
    database,
    *,
    labelled_set="evaluation",
    round_id=0,
    version=1,
    right=20,
    cost=0.001,
    tiny=False,
    status="finished",
):
    """Play out an evaluation, getting the first `right` claims right."""
    body = {
        "version": version,
        "round_id": round_id,
        "labelled_set": labelled_set,
        "tiny": tiny,
        "concurrency": 25,
        "model": "openai/gpt-6-luna",
        "reasoning_effort": "low",
    }
    response = client.post("/api/evaluations", json=body)
    assert response.status_code == 200, response.text
    run = response.json()
    key = answers(database, labelled_set)
    for number, copy in enumerate(run["claims"]):
        claim = client.get(f"/api/claims/{copy['claim_id']}").json()
        decision, payout = key[claim["copy_of"]]
        if number >= right:
            decision, payout = WRONG[decision]
        client.post(f"/api/claims/{copy['claim_id']}/start", json={"thread_id": "t"})
        client.post(
            f"/api/claims/{copy['claim_id']}/decision",
            json={
                "decision": decision,
                "payout": payout,
                "section": "S",
                "reason": "R",
            },
        )
        client.post(
            f"/api/claims/{copy['claim_id']}/model-calls",
            json={
                "run_id": run["run_id"],
                "model": "openai/gpt-6-luna",
                "input_tokens": 1,
                "output_tokens": 1,
                "cost": cost,
            },
        )
    client.post(f"/api/runs/{run['run_id']}/finish", json={"status": status})
    return run["run_id"]


def first_evaluations(client, database, round_id, right=(20, 15, 15)):
    play(client, database, round_id=round_id, right=right[0])
    play(client, database, labelled_set="held_out", round_id=round_id, right=right[1])
    play(client, database, labelled_set="held_out", round_id=round_id, right=right[2])


def propose(client, round_id, change=CHANGE):
    response = client.post(f"/api/rounds/{round_id}/change-proposals", json=change)
    assert response.status_code == 200, response.text
    return response.json()


def decided(client, proposal_id, decision="approve", message=""):
    response = client.post(
        f"/api/proposals/{proposal_id}/decided",
        json={"decision": decision, "message": message, "handler": "Dana Whitfield"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def try_version(client, round_id):
    proposal = propose(client, round_id)
    decided(client, proposal["proposal_id"])
    response = client.post(
        f"/api/rounds/{round_id}/versions",
        json={"proposal_id": proposal["proposal_id"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["version_tried"]


def current(client):
    return client.get("/api/configuration").json()["version"]


# Starting a round


def test_a_round_starts_on_the_current_version_recipe_and_settings(client):
    started = start_round(client)
    assert (started["base_version"], started["recipe_version"]) == (1, 1)
    assert started["settings"]["settings_id"] == 1
    assert started["stage"] == "first_evaluations"
    assert started["evaluations_needed"] == {"evaluation": 1, "held_out": 2}
    assert started["thread_id"].startswith(f"round-{started['round_id']}-")
    assert started["cost"] == 0
    assert started["spending_left"] == 0.5


def test_only_one_round_is_open_at_a_time(client, agent_calls):
    start_round(client)
    second = client.post("/api/rounds", json={"started_by": "Dana Whitfield"})
    assert second.status_code == 409
    assert second.json()["detail"] == "Round 1 is open"
    refused = client.post("/api/round-requests")
    assert refused.status_code == 409
    assert agent_calls == []


def test_a_round_request_reaches_the_service_with_who_started_it(client, agent_calls):
    assert client.post("/api/round-requests").status_code == 202
    assert agent_calls == ["/api/rounds"]
    assert agent_calls.bodies == [{"started_by": "Dana Whitfield"}]


def test_a_round_keeps_the_settings_it_started_with(client):
    round_id = start_round(client)["round_id"]
    change_settings(client, round_spending_limit=2.0, improver_concurrency=5)
    kept = client.get(f"/api/rounds/{round_id}").json()
    assert kept["settings"]["round_spending_limit"] == 0.5
    assert kept["settings"]["improver_concurrency"] == 25
    assert kept["spending_left"] == 0.5


# A version's scores


def test_a_versions_scores_count_only_its_rounds_whole_finished_evaluations(
    client, database
):
    round_id = start_round(client)["round_id"]
    play(client, database, right=25)
    play(client, database, round_id=round_id, right=5, tiny=True)
    play(client, database, round_id=round_id, right=0, status="stopped")
    play(client, database, round_id=round_id, right=20)
    play(client, database, round_id=round_id, right=10)
    [version] = client.get("/api/configuration/versions").json()
    scores = version["scores"]["evaluation"]
    assert scores["runs"] == 2
    assert scores["accuracy"] == pytest.approx((20 + 10) / 50)
    assert scores["grade"] == pytest.approx(2.05)
    assert version["scores"]["held_out"] is None
    assert client.get(f"/api/rounds/{round_id}").json()["evaluations_needed"] == {
        "evaluation": 0,
        "held_out": 2,
    }


# What the improver reads


def test_the_improvers_view_holds_nothing_from_the_held_out_set_but_its_scores(
    client, database
):
    round_id = start_round(client)["round_id"]
    first_evaluations(client, database, round_id)
    view = client.get(f"/api/rounds/{round_id}/view")
    text = view.text
    with closing(sqlite3.connect(database)) as db:
        held_out = db.execute(
            "SELECT claim_id, reason, reference FROM answer_key"
            " WHERE labelled_set = 'held_out'"
        ).fetchall()
        # A reference such as "Policy wording, section 5" may be in both sets
        shared = {
            reference
            for (reference,) in db.execute(
                "SELECT reference FROM answer_key WHERE labelled_set = 'evaluation'"
            )
        }
        copies = db.execute(
            "SELECT claim_id FROM claims WHERE copy_of IN"
            " (SELECT claim_id FROM held_out_claims)"
        ).fetchall()
    for claim_id, reason, reference in held_out:
        assert claim_id not in text
        assert reason not in text
        if reference not in shared:
            assert reference not in text
    for (copy,) in copies:
        assert copy not in text
    found = view.json()
    assert found["scores"]["held_out"]["runs"] == 2
    assert found["scores"]["held_out"]["accuracy"] == pytest.approx(0.6)
    assert len(found["wrong"]) == 5
    assert len(found["explained_least_well"]) == 5
    wrong = found["wrong"][0]
    assert wrong["claim_id"].startswith("CLM-10")
    assert set(wrong["handler"]) == {"decision", "payout", "reason", "reference"}
    assert set(wrong["judge"]) == {"grade", "letter", "same_grounds", "same_section"}
    assert found["objectives_on_the_held_out_set"] == {"accuracy": 0.6, "grade": 1.0}
    assert found["rule"].startswith("A new version is kept")
    assert [m["model"] for m in found["models_allowed"]][0] == "openai/gpt-6-luna"
    assert found["spending_left"] == pytest.approx(0.5 - 75 * 0.001 - 75 * 0.00002)


# Proposals


def test_a_proposal_changes_nothing_until_it_is_approved(client):
    round_id = start_round(client)["round_id"]
    proposal = propose(client, round_id)
    assert proposal["status"] == "waiting"
    assert proposal["model_before"] == "openai/gpt-6-luna"
    assert [line["text"] for line in proposal["diff"] if line["kind"] == "added"] == [
        "Refer a claim when a required document is missing."
    ]
    assert len(client.get("/api/configuration/versions").json()) == 1
    assert client.get(f"/api/rounds/{round_id}").json()["stage"] == "waiting_for_change"
    refused = client.post(
        f"/api/rounds/{round_id}/versions",
        json={"proposal_id": proposal["proposal_id"]},
    )
    assert refused.status_code == 409
    assert len(client.get("/api/configuration/versions").json()) == 1


def test_a_second_proposal_waits_for_the_first(client):
    round_id = start_round(client)["round_id"]
    propose(client, round_id)
    second = client.post(f"/api/rounds/{round_id}/change-proposals", json=CHANGE)
    assert second.status_code == 409


def test_a_rejection_records_its_reason(client):
    round_id = start_round(client)["round_id"]
    proposal = propose(client, round_id)
    rejected = decided(client, proposal["proposal_id"], "reject", "Too broad a rule")
    assert (rejected["status"], rejected["message"]) == ("rejected", "Too broad a rule")
    assert rejected["decided_by"] == "Dana Whitfield"
    assert client.get(f"/api/rounds/{round_id}").json()["stage"] == "improving"
    no_reason = client.post(
        f"/api/proposals/{propose(client, round_id)['proposal_id']}/decided",
        json={"decision": "reject", "message": " ", "handler": "Dana Whitfield"},
    )
    assert no_reason.status_code == 422


def test_a_change_outside_the_models_allowed_is_refused_with_the_reason(client):
    round_id = start_round(client)["round_id"]
    proposal = propose(client, round_id, CHANGE | {"reasoning_effort": "high"})
    assert proposal["status"] == "refused"
    assert proposal["message"] == (
        "openai/gpt-6-luna at high isn't allowed. Choose from the models allowed."
    )
    assert client.get(f"/api/rounds/{round_id}").json()["stage"] == "first_evaluations"
    assert propose(client, round_id)["status"] == "waiting"


def test_an_approved_change_is_on_trial_and_a_kept_verdict_makes_it_current(
    client, database
):
    round_id = start_round(client)["round_id"]
    first_evaluations(client, database, round_id)
    version = try_version(client, round_id)
    assert version == 2
    [trial, _] = client.get("/api/configuration/versions").json()
    assert (trial["status"], trial["approved_by"], trial["proposed_by"]) == (
        "on_trial",
        "Dana Whitfield",
        "Improver",
    )
    assert trial["what_changed"] == "1 line added and 0 removed"
    assert trial["base_version"] == 1
    assert current(client) == 1
    # Held-out accuracy goes from 0.60 to 0.76, past the noise of 0.10
    play(client, database, round_id=round_id, version=2, right=22)
    play(
        client,
        database,
        labelled_set="held_out",
        round_id=round_id,
        version=2,
        right=19,
    )
    play(
        client,
        database,
        labelled_set="held_out",
        round_id=round_id,
        version=2,
        right=19,
    )
    verdict = client.post(f"/api/rounds/{round_id}/verdict").json()
    assert (verdict["verdict"], verdict["why"]) == ("kept", "accuracy improved")
    assert verdict["held_out_before"]["accuracy"] == pytest.approx(0.6)
    assert verdict["held_out_after"]["accuracy"] == pytest.approx(0.76)
    assert current(client) == 2
    stopped = client.post(f"/api/rounds/{round_id}/stop").json()
    assert stopped["stage"] == "stopped"
    assert current(client) == 2


def test_a_version_without_all_its_evaluations_is_rolled_back(client, database):
    round_id = start_round(client)["round_id"]
    first_evaluations(client, database, round_id)
    try_version(client, round_id)
    play(client, database, round_id=round_id, version=2, right=25)
    play(
        client,
        database,
        labelled_set="held_out",
        round_id=round_id,
        version=2,
        right=25,
    )
    verdict = client.post(f"/api/rounds/{round_id}/verdict").json()
    assert (verdict["verdict"], verdict["why"]) == (
        "rolled_back",
        "its evaluations didn't all finish",
    )
    assert current(client) == 1


def test_a_stopped_round_leaves_the_current_version_as_it_was(
    client, database, agent_calls
):
    round_id = start_round(client)["round_id"]
    first_evaluations(client, database, round_id)
    try_version(client, round_id)
    stopped = client.post(f"/api/rounds/{round_id}/stop").json()
    assert (stopped["stage"], stopped["stopped_by"]) == ("stopped", "Dana Whitfield")
    assert stopped["verdict"] is None
    versions = client.get("/api/configuration/versions").json()
    assert [(v["version"], v["status"]) for v in versions] == [
        (2, "stopped"),
        (1, "kept"),
    ]
    assert current(client) == 1
    assert agent_calls == [f"/api/rounds/{round_id}/stop"]


def test_a_stopped_round_records_nothing_more(client, database):
    round_id = start_round(client)["round_id"]
    run_id = play(client, database, round_id=round_id, right=20, status="finished")
    client.post(f"/api/rounds/{round_id}/stop")
    body = {"model": "m", "input_tokens": 1, "output_tokens": 1, "cost": 0.1}
    for path, sent in [
        ("stage", {"stage": "improving", "progress": 0}),
        ("change-proposals", CHANGE),
        ("recipe-proposals", {"recipe": "1. Read.", "reason": "R"}),
        ("model-calls", body),
        ("verdict", None),
        ("finish", None),
        ("stop", None),
    ]:
        response = client.post(f"/api/rounds/{round_id}/{path}", json=sent)
        assert response.status_code == 409, path
        assert response.json()["detail"] == f"Round {round_id} has stopped"
    evaluation = {
        "version": 1,
        "round_id": round_id,
        "labelled_set": "evaluation",
        "tiny": True,
        "concurrency": 5,
        "model": "m",
        "reasoning_effort": "low",
    }
    assert client.post("/api/evaluations", json=evaluation).status_code == 409
    assert client.get(f"/api/rounds/{round_id}").json()["evaluations"] == [run_id]


def test_an_approved_recipe_becomes_the_current_recipe(client):
    round_id = start_round(client)["round_id"]
    proposal = client.post(
        f"/api/rounds/{round_id}/recipe-proposals",
        json={
            "recipe": "1. Read the results.\n2. Propose one rule.",
            "reason": "Simpler",
        },
    ).json()
    assert proposal["kind"] == "recipe"
    assert client.get(f"/api/rounds/{round_id}").json()["stage"] == "waiting_for_recipe"
    decided(client, proposal["proposal_id"])
    made = client.post(
        f"/api/rounds/{round_id}/recipes", json={"proposal_id": proposal["proposal_id"]}
    )
    assert made.status_code == 200
    recipes = client.get("/api/recipes").json()
    assert [(r["version"], r["current"]) for r in recipes] == [(2, True), (1, False)]
    assert recipes[0]["approved_by"] == "Dana Whitfield"
    assert any(line["kind"] == "removed" for line in recipes[0]["diff"])
    finished = client.post(f"/api/rounds/{round_id}/finish").json()
    assert finished["stage"] == "finished"
    assert start_round(client)["recipe_version"] == 2


def test_a_round_that_proposes_nothing_finishes_with_no_version_tried(client):
    round_id = start_round(client)["round_id"]
    finished = client.post(f"/api/rounds/{round_id}/finish").json()
    assert (finished["stage"], finished["version_tried"]) == ("finished", None)


def test_a_restart_stops_a_working_round_and_leaves_a_waiting_one(client):
    working = start_round(client)["round_id"]
    stopped = client.post("/api/rounds/stop-working").json()
    assert [r["round_id"] for r in stopped] == [working]
    assert stopped[0]["stopped_by"] == "A restart"
    waiting = start_round(client)["round_id"]
    propose(client, waiting)
    assert client.post("/api/rounds/stop-working").json() == []
    assert client.get(f"/api/rounds/{waiting}").json()["stage"] == "waiting_for_change"


# A handler's decision goes through the service


def test_a_decision_goes_to_the_service_with_the_handler(client, agent_calls):
    round_id = start_round(client)["round_id"]
    proposal_id = propose(client, round_id)["proposal_id"]
    response = client.post(
        f"/api/proposals/{proposal_id}/decision",
        json={"decision": "reject", "message": "Too broad"},
    )
    assert response.status_code == 202
    assert agent_calls == [f"/api/proposals/{proposal_id}/decision"]
    assert agent_calls.bodies == [
        {"decision": "reject", "message": "Too broad", "handler": "Dana Whitfield"}
    ]
    proposal = client.get(f"/api/rounds/{round_id}").json()["proposals"][0]
    assert (proposal["status"], proposal["decided_by"]) == ("waiting", None)


def test_the_services_refusal_is_passed_on_and_nothing_recorded(client, agent_calls):
    round_id = start_round(client)["round_id"]
    proposal_id = propose(client, round_id)["proposal_id"]
    agent_calls.status, agent_calls.detail = 409, "Dispatch 4 is running"
    response = client.post(
        f"/api/proposals/{proposal_id}/decision",
        json={"decision": "approve", "message": ""},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Dispatch 4 is running"
    proposal = client.get(f"/api/rounds/{round_id}").json()["proposals"][0]
    assert proposal["status"] == "waiting"


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/round-requests", None),
        ("/api/rounds/1/stop", None),
        ("/api/proposals/1/decision", {"decision": "approve", "message": ""}),
    ],
)
def test_round_actions_need_a_handler_who_signs_off_over_the_limit(
    client, anonymous, agent_calls, path, body
):
    round_id = start_round(client)["round_id"]
    propose(client, round_id)
    assert anonymous.post(path, json=body).status_code == 401
    refused = anonymous.post(path, json=body, headers=signed_in(MARCUS))
    assert refused.status_code == 403
    assert refused.json()["detail"].startswith(
        "Marcus Oyelaran can't sign off payouts over $1,000.00, so can't"
    )
    assert agent_calls == []
    after = client.get(f"/api/rounds/{round_id}").json()
    assert after["stage"] == "waiting_for_change"
    assert after["proposals"][0]["status"] == "waiting"


# Spending


def test_an_evaluation_likely_to_cost_more_than_whats_left_is_refused(client, database):
    round_id = start_round(client)["round_id"]
    # 25 claims at $0.012 a claim is $0.30, leaving $0.20 - 25 * $0.00002 for the judge
    play(client, database, round_id=round_id, cost=0.012)
    body = {
        "version": 1,
        "round_id": round_id,
        "labelled_set": "held_out",
        "tiny": False,
        "concurrency": 25,
        "model": "openai/gpt-6-luna",
        "reasoning_effort": "low",
    }
    refused = client.post("/api/evaluations", json=body)
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        f"Refused: the evaluation could cost about $0.30, and $0.20 of round"
        f" {round_id}'s spending limit is left"
    )
    tiny = client.post("/api/evaluations", json=body | {"tiny": True})
    assert tiny.status_code == 200


def test_a_model_with_no_runs_is_estimated_from_the_current_models_prices(
    client, database
):
    change_settings(client, round_spending_limit=0.1)
    round_id = start_round(client)["round_id"]
    # $0.025 for Luna's 25 claims and $0.0005 for the judge leaves $0.0745
    play(client, database, round_id=round_id, cost=0.001)
    # Gemini Flash Lite is 3 times Luna's input price and 5 times its output price,
    # so 25 claims are estimated at 25 * $0.001 * 5 = $0.125, and 5 at $0.025
    body = {
        "version": 1,
        "round_id": round_id,
        "labelled_set": "held_out",
        "tiny": False,
        "concurrency": 25,
        "model": "google/gemini-3.5-flash-lite",
        "reasoning_effort": "minimal",
    }
    refused = client.post("/api/evaluations", json=body)
    assert refused.status_code == 409
    assert "and $0.07 of round" in refused.json()["detail"]
    assert (
        client.post("/api/evaluations", json=body | {"tiny": True}).status_code == 200
    )


def test_once_a_round_has_spent_its_limit_no_new_claim_starts(client, database):
    round_id = start_round(client)["round_id"]
    client.post(
        f"/api/rounds/{round_id}/model-calls",
        json={
            "model": "openai/gpt-6-luna",
            "input_tokens": 1,
            "output_tokens": 1,
            "cost": 0.5,
        },
    )
    body = {
        "version": 1,
        "round_id": round_id,
        "labelled_set": "evaluation",
        "tiny": True,
        "concurrency": 5,
        "model": "openai/gpt-6-luna",
        "reasoning_effort": "low",
    }
    run = client.post("/api/evaluations", json=body).json()
    copy = run["claims"][0]["claim_id"]
    started = client.post(f"/api/claims/{copy}/start", json={"thread_id": "t"})
    assert started.status_code == 409
    assert started.json()["detail"] == f"Round {round_id} has spent its limit"
    finished = client.post(
        f"/api/runs/{run['run_id']}/finish", json={"status": "finished"}
    ).json()
    assert finished["status"] == "stopped"


def test_a_rounds_cost_adds_up_the_improver_its_evaluations_and_the_judge(
    client, database
):
    round_id = start_round(client)["round_id"]
    play(client, database, round_id=round_id, cost=0.001, tiny=True)
    client.post(
        f"/api/rounds/{round_id}/model-calls",
        json={
            "model": "openai/gpt-6-luna",
            "input_tokens": 1,
            "output_tokens": 1,
            "cost": 0.01,
        },
    )
    found = client.get(f"/api/rounds/{round_id}").json()
    assert found["cost"] == pytest.approx(0.01 + 5 * 0.001 + 5 * 0.00002)
    assert found["spending_left"] == pytest.approx(0.5 - found["cost"])
    assert json.dumps(found)
