import sqlite3
from contextlib import closing

from backend.database import CLAIM_INSTRUCTIONS

DISPATCH = {"concurrency": 3, "model": "m", "reasoning_effort": "low"}


def add_version(database, version, status="kept"):
    """Add a version as an approved change would, without a round."""
    with closing(sqlite3.connect(database)) as db, db:
        db.execute(
            "INSERT INTO agent_versions (version, instructions, model,"
            " reasoning_effort, what_changed, reason, proposed_by, approved_by,"
            " approved_at, base_version, status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                version,
                f"Instructions {version}",
                "google/gemini-3.5-flash-lite",
                "minimal",
                "A rule for referrals",
                "Fewer wrongful approvals",
                "Improver",
                "Dana Whitfield",
                "2026-12-27T10:00:00+00:00",
                version - 1,
                status,
            ),
        )


def test_seeding_makes_version_1_from_the_instructions(client):
    version = client.get("/api/configuration").json()
    assert version == {
        "version": 1,
        "instructions": CLAIM_INSTRUCTIONS.read_text(encoding="utf-8"),
        "model": "openai/gpt-6-luna",
        "reasoning_effort": "low",
    }
    [listed] = client.get("/api/configuration/versions").json()
    assert listed["status"] == "kept"
    assert listed["current"] is True
    assert listed["proposed_by"] == listed["approved_by"] == "UnderCover"


def test_the_claim_agents_version_holds_no_scores(client, database):
    add_version(database, 2)
    for path in ("/api/configuration", "/api/configuration/versions/2"):
        assert set(client.get(path).json()) == {
            "version",
            "instructions",
            "model",
            "reasoning_effort",
        }


def test_the_current_version_is_the_newest_kept(client, database):
    add_version(database, 2)
    add_version(database, 3, status="rolled_back")
    assert client.get("/api/configuration").json()["version"] == 2
    versions = client.get("/api/configuration/versions").json()
    assert [(v["version"], v["current"]) for v in versions] == [
        (3, False),
        (2, True),
        (1, False),
    ]
    assert client.get("/api/configuration/versions/9").status_code == 404


def test_a_dispatch_and_an_evaluation_record_their_version(client, database):
    add_version(database, 2)
    dispatch = client.post("/api/dispatches", json=DISPATCH | {"version": 2}).json()
    assert dispatch["version"] == 2
    evaluation = client.post(
        "/api/evaluations",
        json=DISPATCH
        | {"version": 1, "labelled_set": "evaluation", "tiny": True, "round_id": 0},
    ).json()
    assert evaluation["version"] == 1
    unknown = client.post("/api/dispatches", json=DISPATCH | {"version": 9})
    assert unknown.status_code == 404
