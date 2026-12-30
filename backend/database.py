"""The UnderCover database, seeded from the business data in data/.

The tables are defined once with SQLAlchemy Core, so every query runs on SQLite
and on Postgres. With DATABASE_URL in the environment the backend uses that
Postgres database (Supabase), with its tables in the undercover schema, set on
each connection. Otherwise it uses SQLite at UNDERCOVER_DB or undercover.db.
"""

import json
import os
import re
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    Engine,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    insert,
    inspect,
    select,
    text,
)
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CLAIM_INSTRUCTIONS = Path(__file__).parent / "instructions_claim.md"
FIRST_RECIPE = Path(__file__).parent / "recipe.md"
SEEDED_BY = "UnderCover"
SCHEMA = "undercover"
MAX_CONNECTIONS = 4
WAIT_FOR_CONNECTION = 300
"""Seconds a request waits for a free connection, so a busy swarm waits, not fails."""

metadata = MetaData()

settings = Table(
    "settings",
    metadata,
    Column("settings_id", Integer, primary_key=True, autoincrement=True),
    Column("values", Text, nullable=False),
    Column("changed_by", String, nullable=False),
    Column("changed_at", String, nullable=False),
)
"""Every version of the platform's settings, as JSON; the newest is current."""
agent_versions = Table(
    "agent_versions",
    metadata,
    Column("version", Integer, primary_key=True, autoincrement=False),
    Column("instructions", Text, nullable=False),
    Column("model", String, nullable=False),
    Column("reasoning_effort", String, nullable=False),
    Column("what_changed", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("proposed_by", String, nullable=False),
    Column("approved_by", String, nullable=False),
    Column("approved_at", String, nullable=False),
    Column("round_id", Integer),
    Column("base_version", Integer),
    Column("status", String, nullable=False),
)
"""The claim agent's configuration in versions, each with the version it changed.
The newest kept one is current."""
handlers = Table(
    "handlers",
    metadata,
    Column("handler_id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("role", String, nullable=False),
    Column("email", String, nullable=False, unique=True),
    Column("can_approve_over_limit", Boolean, nullable=False),
)
customers = Table(
    "customers",
    metadata,
    Column("customer_id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("record", Text, nullable=False),
)
policies = Table(
    "policies",
    metadata,
    Column("policy_id", String, primary_key=True),
    Column("record", Text, nullable=False),
)
claims = Table(
    "claims",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False),
    Column("record", Text, nullable=False),
    Column("status", String, nullable=False),
    Column("thread_id", String),
    Column("decision_id", Integer),
    Column("failure", Text),
    Column("failures", Integer, nullable=False, default=0),
    Column("evaluation_id", Integer),
    Column("copy_of", String),
)
"""Every claim: the queue's, and each evaluation's copies, out of the queue."""
decisions = Table(
    "decisions",
    metadata,
    Column("decision_id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    Column("decision", String, nullable=False),
    Column("payout", Float, nullable=False),
    Column("section", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("decided_at", String, nullable=False),
    Column("approval_limit", Float, nullable=False),
    Column("signed_off_by", String),
    Column("signed_off_at", String),
)
payments = Table(
    "payments",
    metadata,
    Column("decision_id", ForeignKey("decisions.decision_id"), primary_key=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    Column("amount", Float, nullable=False),
    Column("paid_at", String, nullable=False),
    Column("signed_off_by", String),
    Column("signed_off_at", String),
)
runs = Table(
    "runs",
    metadata,
    Column("run_id", Integer, primary_key=True, autoincrement=True),
    Column("kind", String, nullable=False),
    Column("version", ForeignKey("agent_versions.version"), nullable=False),
    Column("concurrency", Integer, nullable=False),
    Column("model", String, nullable=False),
    Column("reasoning_effort", String, nullable=False),
    Column("labelled_set", String),
    Column("tiny", Boolean, nullable=False, default=False),
    Column("round_id", Integer),
    Column("status", String, nullable=False),
    Column("started_at", String, nullable=False),
    Column("finished_at", String),
    Column("summary", Text),
)
"""A dispatch of the queue, or an evaluation on a labelled set."""
run_claims = Table(
    "run_claims",
    metadata,
    Column("run_id", ForeignKey("runs.run_id"), primary_key=True),
    Column("claim_id", ForeignKey("claims.claim_id"), primary_key=True),
    Column("position", Integer, nullable=False),
)
"""The claims a run set out to work, in the order it chose them."""
feedback = Table(
    "feedback",
    metadata,
    Column("feedback_id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    Column("handler_id", ForeignKey("handlers.handler_id"), nullable=False),
    Column("handler_name", String, nullable=False),
    Column("text", Text, nullable=False),
    Column("created_at", String, nullable=False),
)
sections = Table(
    "sections",
    metadata,
    Column("document", String, primary_key=True),
    Column("number", Integer, primary_key=True),
    Column("title", String, nullable=False),
    Column("text", Text, nullable=False),
)
reads = Table(
    "reads",
    metadata,
    Column("read_id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    Column("thread_id", String, nullable=False),
    Column("document", String, nullable=False),
    Column("number", Integer, nullable=False),
    Column("read_at", String, nullable=False),
    UniqueConstraint("claim_id", "thread_id", "document", "number"),
)
steps = Table(
    "steps",
    metadata,
    Column("step_id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    Column("thread_id", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("content", Text, nullable=False),
    Column("created_at", String, nullable=False),
)

held_out_claims = Table(
    "held_out_claims",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False),
    Column("record", Text, nullable=False),
)
"""The held-out set's claims, which never join the queue."""
answer_key = Table(
    "answer_key",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("labelled_set", String, nullable=False),
    Column("decision", String, nullable=False),
    Column("payout", Float, nullable=False),
    Column("reason", Text, nullable=False),
    Column("reference", Text, nullable=False),
    Column("tiny", Boolean, nullable=False),
)
"""The handlers' decisions on both labelled sets. Only scoring and the judge read
it, and the improver sees the evaluation set's."""
grades = Table(
    "grades",
    metadata,
    Column("claim_id", ForeignKey("claims.claim_id"), primary_key=True),
    Column("run_id", ForeignKey("runs.run_id"), nullable=False),
    Column("score", Float, nullable=False),
    Column("letter", String, nullable=False),
    Column("same_grounds", Float, nullable=False),
    Column("same_section", Float, nullable=False),
    Column("cost", Float, nullable=False),
)
"""The judge's grade on each evaluation copy it graded."""
model_calls = Table(
    "model_calls",
    metadata,
    Column("call_id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    Column("run_id", ForeignKey("runs.run_id")),
    Column("thread_id", String, nullable=False),
    Column("model", String, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    Column("created_at", String, nullable=False),
)
work = Table(
    "work",
    metadata,
    Column("work_id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    Column("run_id", ForeignKey("runs.run_id")),
    Column("thread_id", String, nullable=False),
    Column("agent", Integer, nullable=False),
    Column("started_at", String, nullable=False),
    Column("finished_at", String),
)
"""Each run of the claim graph on a claim: when it started and finished."""

rounds = Table(
    "rounds",
    metadata,
    Column("round_id", Integer, primary_key=True, autoincrement=True),
    Column("thread_id", String, nullable=False),
    Column("recipe_version", Integer, nullable=False),
    Column("settings_id", ForeignKey("settings.settings_id"), nullable=False),
    Column("base_version", ForeignKey("agent_versions.version"), nullable=False),
    Column("stage", String, nullable=False),
    Column("progress", Integer, nullable=False),
    Column("version_tried", Integer),
    Column("reason", Text),
    Column("held_out_before", Text),
    Column("held_out_after", Text),
    Column("verdict", String),
    Column("why", Text),
    Column("started_by", String, nullable=False),
    Column("started_at", String, nullable=False),
    Column("finished_at", String),
    Column("stopped_by", String),
)
"""Each round of the improver: its recipe, its settings, the version it was
improving (the current one when it started) and what it tried."""
proposals = Table(
    "proposals",
    metadata,
    Column("proposal_id", Integer, primary_key=True, autoincrement=True),
    Column("round_id", ForeignKey("rounds.round_id"), nullable=False),
    Column("kind", String, nullable=False),
    Column("arguments", Text, nullable=False),
    Column("status", String, nullable=False),
    Column("proposed_at", String, nullable=False),
    Column("decided_by", String),
    Column("decided_at", String),
    Column("message", Text),
)
"""Each change or recipe the improver proposed, and what a handler decided."""
recipes = Table(
    "recipes",
    metadata,
    Column("version", Integer, primary_key=True, autoincrement=False),
    Column("text", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("approved_by", String, nullable=False),
    Column("approved_at", String, nullable=False),
    Column("round_id", Integer),
)
"""The improver's recipe in versions. The newest is current."""
improver_calls = Table(
    "improver_calls",
    metadata,
    Column("call_id", Integer, primary_key=True, autoincrement=True),
    Column("round_id", ForeignKey("rounds.round_id"), nullable=False),
    Column("model", String, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    Column("created_at", String, nullable=False),
)
"""Each of the improver's own model calls, with its round."""

paid = payments.alias("paid")
claim_view = select(
    claims.c.claim_id,
    claims.c.record,
    claims.c.status,
    claims.c.thread_id,
    claims.c.decision_id,
    claims.c.failure,
    claims.c.evaluation_id,
    claims.c.copy_of,
    customers.c.name.label("customer_name"),
    decisions.c.decision,
    decisions.c.payout,
    decisions.c.section,
    decisions.c.reason,
    decisions.c.decided_at,
    decisions.c.approval_limit,
    decisions.c.signed_off_by,
    decisions.c.signed_off_at,
    payments.c.amount,
    payments.c.paid_at,
    payments.c.signed_off_by.label("paid_signed_off_by"),
    payments.c.signed_off_at.label("paid_signed_off_at"),
    select(func.coalesce(func.sum(paid.c.amount), 0.0))
    .where(paid.c.claim_id == claims.c.claim_id)
    .scalar_subquery()
    .label("amount_paid"),
    select(func.count())
    .where(feedback.c.claim_id == claims.c.claim_id)
    .scalar_subquery()
    .label("feedback_count"),
).select_from(
    claims.join(customers, customers.c.customer_id == claims.c.customer_id)
    .outerjoin(decisions, decisions.c.decision_id == claims.c.decision_id)
    .outerjoin(payments, payments.c.decision_id == claims.c.decision_id)
)
"""Each claim with its customer, decision, payment, total paid and feedback count."""


def database_path() -> Path:
    """Return the SQLite file from UNDERCOVER_DB, or undercover.db at the root."""
    return Path(os.getenv("UNDERCOVER_DB", str(ROOT / "undercover.db")))


def database_url() -> str:
    """Return the Postgres URL in DATABASE_URL for psycopg, or the SQLite file's."""
    url = os.getenv("DATABASE_URL")
    if url:
        return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url)
    return f"sqlite:///{database_path()}"


@cache
def engine_for(url: str) -> Engine:
    """Return the engine for a database, made once per URL."""
    if url.startswith("sqlite"):
        # A connection per request, as a reseed replaces the file.
        return create_engine(url, poolclass=NullPool)
    return create_engine(
        url,
        pool_size=MAX_CONNECTIONS,
        max_overflow=0,
        pool_timeout=WAIT_FOR_CONNECTION,
        pool_pre_ping=True,
        connect_args={"options": f"-c search_path={SCHEMA}"},
    )


def engine() -> Engine:
    return engine_for(database_url())


def is_seeded() -> bool:
    """Say whether the database has UnderCover's tables yet."""
    database = engine()
    schema = None if database.dialect.name == "sqlite" else SCHEMA
    return inspect(database).has_table("claims", schema=schema)


def load(name: str) -> Any:
    """Read one of the JSON files in data/."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def split_sections(text: str) -> list[tuple[int, str, str]]:
    """Split a document on its numbered headings into (number, title, text).

    Whatever comes before the first heading is section 0.
    """
    found = list(re.finditer(r"^## (\d+)\. (.+)$", text, flags=re.MULTILINE))
    ends = [m.start() for m in found[1:]] + [len(text)]
    sections = [(0, "About this document", text[: found[0].start()].strip())]
    for heading, end in zip(found, ends, strict=True):
        sections.append(
            (int(heading[1]), heading[2], text[heading.start() : end].strip())
        )
    return sections


def seed() -> dict[str, int]:
    """Rebuild UnderCover's tables from data/ and count what they hold.

    The held-out claims and the handlers' decisions in data/evals/ go in tables
    of their own: no claim operation reads them, and only scoring reads the
    decisions.
    """
    company = load("company.json")
    all_handlers = load("handlers.json")
    all_customers = load("customers.json")
    all_policies = load("policies.json")
    all_claims = load("claims.json")
    held_out = load("evals/held_out_claims.json")
    key = [
        (labelled_set, decision)
        for labelled_set, name in (
            ("evaluation", "evals/decisions.json"),
            ("held_out", "evals/held_out_decisions.json"),
        )
        for decision in load(name)
    ]
    wording = (DATA / "policy_wording.md").read_text(encoding="utf-8")
    manual = (DATA / "claims_manual.md").read_text(encoding="utf-8")
    seeded_at = datetime.now(UTC).isoformat(timespec="seconds")
    database = engine()
    if database.dialect.name == "sqlite":
        database_path().unlink(missing_ok=True)
    with database.begin() as db:
        if database.dialect.name == "postgresql":
            db.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        db.execute(text("DROP TABLE IF EXISTS todos"))
        metadata.drop_all(db)
        metadata.create_all(db)
        db.execute(
            insert(settings),
            {
                "values": json.dumps(
                    {"approval_limit": company["payout_approval_limit"]}
                    | load("improvement.json")
                ),
                "changed_by": SEEDED_BY,
                "changed_at": seeded_at,
            },
        )
        db.execute(
            insert(agent_versions),
            {
                "version": 1,
                "instructions": CLAIM_INSTRUCTIONS.read_text(encoding="utf-8"),
                "model": "openai/gpt-6-luna",
                "reasoning_effort": "low",
                "what_changed": "The claim agent as it was before versions",
                "reason": "The starting point",
                "proposed_by": SEEDED_BY,
                "approved_by": SEEDED_BY,
                "approved_at": seeded_at,
                "status": "kept",
            },
        )
        db.execute(
            insert(recipes),
            {
                "version": 1,
                "text": FIRST_RECIPE.read_text(encoding="utf-8"),
                "reason": "The lab's first recipe",
                "approved_by": SEEDED_BY,
                "approved_at": seeded_at,
            },
        )
        db.execute(
            insert(sections),
            [
                {"document": document, "number": n, "title": title, "text": body}
                for document, text_ in (("wording", wording), ("manual", manual))
                for n, title, body in split_sections(text_)
            ],
        )
        db.execute(
            insert(handlers),
            [
                {column.name: h[column.name] for column in handlers.columns}
                for h in all_handlers
            ],
        )
        db.execute(
            insert(customers),
            [
                {
                    "customer_id": c["customer_id"],
                    "name": c["name"],
                    "record": json.dumps(c),
                }
                for c in all_customers
            ],
        )
        db.execute(
            insert(policies),
            [
                {"policy_id": p["policy_id"], "record": json.dumps(p)}
                for p in all_policies
            ],
        )
        db.execute(
            insert(claims),
            [
                {
                    "claim_id": c["claim_id"],
                    "customer_id": c["customer_id"],
                    "record": json.dumps(c),
                    "status": "waiting",
                    "failures": 0,
                }
                for c in all_claims
            ],
        )
        db.execute(
            insert(held_out_claims),
            [
                {
                    "claim_id": c["claim_id"],
                    "customer_id": c["customer_id"],
                    "record": json.dumps(c),
                }
                for c in held_out
            ],
        )
        db.execute(
            insert(answer_key),
            [
                {
                    "claim_id": d["claim_id"],
                    "labelled_set": labelled_set,
                    "decision": d["decision"],
                    "payout": d["payout"],
                    "reason": d["reason"],
                    "reference": d["reference"],
                    "tiny": d["tiny"],
                }
                for labelled_set, d in key
            ],
        )
    return {
        "claims": len(all_claims),
        "policies": len(all_policies),
        "customers": len(all_customers),
        "handlers": len(all_handlers),
    }
