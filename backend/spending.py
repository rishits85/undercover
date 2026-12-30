"""A round's spending, and whether it may start more work.

A round's spending covers the improver's own model calls, every evaluation it ran
and the judge's grades. An evaluation that is likely to cost more than what's left
is refused, and once the limit is spent, or the round has finished or stopped, no
new claim starts in its evaluations.
"""

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, func, select

from backend.connection import dollars
from backend.database import (
    agent_versions,
    grades,
    improver_calls,
    model_calls,
    rounds,
    run_claims,
    runs,
)
from backend.settings import allowed_models, settings_version

CLOSED = ("finished", "stopped")


def find_round(db: Connection, round_id: int) -> RowMapping:
    """Return one round's row, or raise a 404."""
    row = (
        db.execute(select(rounds).where(rounds.c.round_id == round_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, f"Round {round_id} not found")
    return row


def refuse_unless_open(row: RowMapping) -> None:
    """Refuse anything a finished or stopped round would record."""
    if row["stage"] in CLOSED:
        raise HTTPException(409, f"Round {row['round_id']} has {row['stage']}")


def spent(db: Connection, round_id: int) -> float:
    """What a round has spent: the improver, its evaluations and the judge."""
    in_round = select(runs.c.run_id).where(runs.c.round_id == round_id)
    improver = select(func.coalesce(func.sum(improver_calls.c.cost), 0.0)).where(
        improver_calls.c.round_id == round_id
    )
    claim_agents = select(func.coalesce(func.sum(model_calls.c.cost), 0.0)).where(
        model_calls.c.run_id.in_(in_round)
    )
    judge = select(func.coalesce(func.sum(grades.c.cost), 0.0)).where(
        grades.c.run_id.in_(in_round)
    )
    return round(
        sum(
            db.execute(query).scalar_one() for query in (improver, claim_agents, judge)
        ),
        6,
    )


def spending_left(db: Connection, row: RowMapping) -> float:
    """What's left of a round's spending limit, by the settings it started with."""
    limit = settings_version(db, row["settings_id"]).round_spending_limit
    return round(limit - spent(db, row["round_id"]), 6)


def highest_cost_per_claim(db: Connection, model: str) -> float | None:
    """The highest cost per claim of any evaluation on a model, or None if none."""
    claims = (
        select(func.count())
        .where(run_claims.c.run_id == runs.c.run_id)
        .scalar_subquery()
    )
    cost = (
        select(func.coalesce(func.sum(model_calls.c.cost), 0.0))
        .where(model_calls.c.run_id == runs.c.run_id)
        .scalar_subquery()
    )
    rows = db.execute(
        select(cost, claims).where(
            (runs.c.kind == "evaluation") & (runs.c.model == model)
        )
    ).all()
    per_claim = [total / count for total, count in rows if count]
    return max(per_claim) if per_claim else None


def estimate(db: Connection, model: str, claims: int) -> float:
    """What an evaluation of a number of claims on a model is likely to cost.

    It is the claims times the highest cost per claim seen so far for the model.
    For a model with no runs yet, it is the current model's, scaled by the larger
    of the ratios of their input and output prices.
    """
    seen = highest_cost_per_claim(db, model)
    if seen is not None:
        return claims * seen
    current = db.execute(
        select(agent_versions.c.model)
        .where(agent_versions.c.status == "kept")
        .order_by(agent_versions.c.version.desc())
        .limit(1)
    ).scalar_one()
    seen = highest_cost_per_claim(db, current) or 0.0
    prices = {m.model: m for m in allowed_models()}
    ratio = 1.0
    if model in prices and current in prices:
        new, old = prices[model], prices[current]
        ratios = [
            n / o
            for n, o in (
                (new.input_price, old.input_price),
                (new.output_price, old.output_price),
            )
            if o
        ]
        ratio = max(ratios, default=1.0)
    return claims * seen * ratio


def refuse_unaffordable(db: Connection, round_id: int, model: str, claims: int) -> None:
    """Refuse an evaluation likely to cost more than what's left to spend."""
    row = find_round(db, round_id)
    refuse_unless_open(row)
    likely, left = estimate(db, model, claims), spending_left(db, row)
    if likely > left:
        raise HTTPException(
            409,
            f"Refused: the evaluation could cost about {dollars(likely)}, and"
            f" {dollars(max(left, 0))} of round {round_id}'s spending limit is left",
        )


def refuse_new_claims(db: Connection, run_id: int) -> None:
    """Refuse to start a claim in a round's evaluation once the round can't spend."""
    round_id = db.execute(
        select(runs.c.round_id).where(runs.c.run_id == run_id)
    ).scalar_one_or_none()
    if round_id is None:
        return
    row = find_round(db, round_id)
    refuse_unless_open(row)
    if spending_left(db, row) <= 0:
        raise HTTPException(409, f"Round {round_id} has spent its limit")
