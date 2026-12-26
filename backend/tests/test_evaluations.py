import json

import pytest

from backend.database import DATA

EVALUATION = {"concurrency": 5, "model": "openai/gpt-6-luna", "reasoning_effort": "low"}


def evaluate(client, labelled_set="evaluation", tiny=False):
    body = EVALUATION | {"labelled_set": labelled_set, "tiny": tiny}
    return client.post("/api/evaluations", json=body).json()


def counts(client):
    claims = client.get("/api/claims").json()
    return [(c["claim_id"], c["status"]) for c in claims]


@pytest.mark.parametrize(
    ("labelled_set", "tiny", "copied"),
    [
        (
            "evaluation",
            True,
            ["CLM-1007", "CLM-1015", "CLM-1017", "CLM-1020", "CLM-1021"],
        ),
        (
            "held_out",
            True,
            ["CLM-1104", "CLM-1106", "CLM-1110", "CLM-1112", "CLM-1114"],
        ),
    ],
)
def test_an_evaluation_copies_its_sets_claims(client, labelled_set, tiny, copied):
    queue = counts(client)
    run = evaluate(client, labelled_set, tiny)
    assert (run["kind"], run["labelled_set"], run["tiny"]) == (
        "evaluation",
        labelled_set,
        tiny,
    )
    copies = [c["claim_id"] for c in run["claims"]]
    assert copies == [f"CLM-{run['run_id']}{c[4:]:0>5}" for c in copied]
    first = client.get(f"/api/claims/{copies[0]}").json()
    assert (first["claim_id"], first["copy_of"], first["evaluation_id"]) == (
        copies[0],
        copied[0],
        run["run_id"],
    )
    assert first["status"] == "waiting"
    assert counts(client) == queue


def test_a_whole_set_copies_all_25_claims(client):
    run = evaluate(client, "held_out")
    assert len(run["claims"]) == 25
    assert evaluate(client)["claims"][0]["claim_id"] == f"CLM-{run['run_id'] + 1}01001"
    assert len(client.get("/api/claims").json()) == 25


def test_a_copy_holds_nothing_from_the_handlers_decisions(client):
    run = evaluate(client, "held_out")
    key = json.loads((DATA / "evals" / "held_out_decisions.json").read_text())
    for claim in run["claims"]:
        text = client.get(f"/api/claims/{claim['claim_id']}").text
        copied = next(d for d in key if d["claim_id"] in text)
        assert copied["reason"] not in text
        assert copied["reference"] not in text
        assert "handler_id" not in text


def test_nobody_signs_off_or_sends_back_a_copy(client):
    run = evaluate(client, tiny=True)
    copy = run["claims"][0]["claim_id"]
    client.post(f"/api/claims/{copy}/start", json={"thread_id": "t"})
    client.post(
        f"/api/claims/{copy}/decision",
        json={"decision": "approve", "payout": 1350, "section": "S", "reason": "R"},
    )
    sign_off = client.post(
        f"/api/claims/{copy}/sign-off", json={"handler_id": "HND-01"}
    )
    assert sign_off.status_code == 409
    assert "copy in evaluation" in sign_off.json()["detail"]
    rerun = client.post(
        f"/api/claims/{copy}/rerun", json={"handler_id": "HND-01", "feedback": "F"}
    )
    assert rerun.status_code == 409


def decide(client, run_id, copy, decision, payout):
    client.post(f"/api/claims/{copy}/start", json={"thread_id": f"t-{copy}"})
    client.post(
        f"/api/claims/{copy}/decision",
        json={"decision": decision, "payout": payout, "section": "S", "reason": "Why."},
    )
    client.post(
        f"/api/claims/{copy}/model-calls",
        json={
            "run_id": run_id,
            "model": "m",
            "input_tokens": 1,
            "output_tokens": 1,
            "cost": 0.01,
        },
    )


def test_an_evaluation_is_scored_with_the_labs_measures(client):
    run = evaluate(client, tiny=True)
    run_id = run["run_id"]
    copies = {c["claim_id"][-4:]: c["claim_id"] for c in run["claims"]}
    decide(client, run_id, copies["1007"], "approve", 50)
    decide(client, run_id, copies["1015"], "approve", 300)
    decide(client, run_id, copies["1017"], "decline", 0)
    decide(client, run_id, copies["1020"], "approve", 200)
    client.post(f"/api/runs/{run_id}/finish", json={"status": "stopped"})

    evaluation = client.get(f"/api/evaluations/{run_id}").json()
    measures = evaluation["measures"]
    assert measures["decision_accuracy"] == 0.4
    assert measures["accuracy"] == 0.2
    assert measures["cost_of_mistakes"] == 1890.0
    assert measures["straight_through"] == 0.8
    assert measures["cost_per_claim"] == 0.008
    assert measures["run_seconds"] >= 0
    assert evaluation["run"]["status"] == "stopped"

    rows = {row["copy_of"]: row for row in evaluation["claims"]}
    assert (rows["CLM-1007"]["right"], rows["CLM-1007"]["mistake_cost"]) == (True, 0)
    assert rows["CLM-1015"]["mistake_cost"] == 300
    assert rows["CLM-1017"]["mistake_cost"] == 1500
    assert rows["CLM-1020"]["mistake_cost"] == 40
    assert rows["CLM-1020"]["handler_payout"] == 240
    assert (rows["CLM-1021"]["agent_decision"], rows["CLM-1021"]["mistake_cost"]) == (
        "refer",
        50,
    )
    assert rows["CLM-1021"]["reason"] is None
    assert rows["CLM-1007"]["reason"] == "Why."


def test_evaluations_are_listed_newest_first(client):
    first = evaluate(client, tiny=True)["run_id"]
    second = evaluate(client, "held_out", tiny=True)["run_id"]
    listed = client.get("/api/evaluations").json()
    assert [e["run"]["run_id"] for e in listed] == [second, first]


def test_an_evaluation_is_found_by_its_id(client):
    assert client.get("/api/evaluations/99").status_code == 404
    body = {"concurrency": 3, "model": "m", "reasoning_effort": "low"}
    dispatch = client.post("/api/dispatches", json=body).json()["run_id"]
    assert client.get(f"/api/evaluations/{dispatch}").status_code == 404
    assert client.get(f"/api/runs/{dispatch}").json()["kind"] == "dispatch"


@pytest.mark.parametrize(
    "change", [{"labelled_set": "harder"}, {"concurrency": 26}, {"tiny": "maybe"}]
)
def test_an_evaluation_is_checked(client, change):
    body = EVALUATION | {"labelled_set": "evaluation", "tiny": False} | change
    assert client.post("/api/evaluations", json=body).status_code == 422
