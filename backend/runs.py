"""Runs: dispatches of the queue and evaluations on the labelled sets.

Each run records its claims, and its cost and time come from their records. An
evaluation works waiting copies of a set's claims; finishing it has the judge
grade them, and it is scored against the handlers' decisions.
"""

import json
from collections.abc import Callable
from dataclasses import asdict

from fastapi import (
    APIRouter,
    HTTPException,
)
from sqlalchemy import Connection, delete, func, insert, select, update

from backend import agent_client, judge
from backend.auth import SignedIn
from backend.connection import (
    Database,
    now,
    precise_now,
    seconds_between,
)
from backend.database import (
    answer_key,
    claim_view,
    claims,
    decisions,
    grades,
    held_out_claims,
    model_calls,
    run_claims,
    runs,
    work,
)
from backend.judge import ToGrade
from backend.models import (
    CreateDispatchRequest,
    CreateEvaluationRequest,
    DispatchRequest,
    Evaluation,
    EvaluationClaim,
    EvaluationRequest,
    FinishRunRequest,
    Run,
    RunClaim,
    RunClaimsRequest,
    RunId,
)
from backend.scoring import Answer, Scored, is_right, measure, mistake_cost
from backend.spending import refuse_unaffordable
from backend.summary import build_summary
from backend.versions import find_version

router = APIRouter(prefix="/api")


def work_seconds(db: Connection, condition) -> float:
    """Total the finished work matching a condition, in seconds."""
    rows = db.execute(select(work.c.started_at, work.c.finished_at).where(condition))
    return round(sum(seconds_between(*row) or 0.0 for row in rows), 3)


def model_cost(db: Connection, condition) -> float:
    """Total the cost of the model calls matching a condition."""
    total = db.execute(
        select(func.coalesce(func.sum(model_calls.c.cost), 0.0)).where(condition)
    ).scalar_one()
    return round(total, 6)


def run_claims_of(db: Connection, run_id: int) -> list[RunClaim]:
    """Return a run's claims in the order it chose them, with their work in it."""
    rows = (
        db.execute(
            claim_view.add_columns(run_claims.c.position)
            .join(run_claims, run_claims.c.claim_id == claims.c.claim_id)
            .where(run_claims.c.run_id == run_id)
            .order_by(run_claims.c.position)
        )
        .mappings()
        .all()
    )
    found = []
    for row in rows:
        in_run = (work.c.claim_id == row["claim_id"]) & (work.c.run_id == run_id)
        spans = db.execute(
            select(work.c.agent, work.c.started_at)
            .where(in_run)
            .order_by(work.c.work_id)
        ).all()
        found.append(
            RunClaim(
                claim_id=row["claim_id"],
                summary=json.loads(row["record"])["summary"],
                status=row["status"],
                decision=row["decision"],
                payout=row["payout"],
                agent=spans[-1].agent if spans else None,
                started_at=spans[0].started_at if spans else None,
                seconds=work_seconds(db, in_run),
                cost=model_cost(
                    db,
                    (model_calls.c.claim_id == row["claim_id"])
                    & (model_calls.c.run_id == run_id),
                ),
            )
        )
    return found


def find_run(db: Connection, run_id: int) -> Run:
    """Return one run with its claims, cost and time, or raise a 404."""
    row = (
        db.execute(select(runs).where(runs.c.run_id == run_id)).mappings().one_or_none()
    )
    if row is None:
        raise HTTPException(404, f"Run {run_id} not found")
    ended = row["finished_at"] or now()
    return Run(
        **row,
        cost=model_cost(db, model_calls.c.run_id == run_id),
        seconds=seconds_between(row["started_at"], ended) or 0.0,
        claims=run_claims_of(db, run_id),
    )


@router.post("/dispatches", operation_id="create_dispatch")
def create_dispatch(request: CreateDispatchRequest, db: Database) -> Run:
    """Create a dispatch of the queue, with its number of claim agents at once."""
    run_id = db.execute(
        insert(runs)
        .values(
            kind="dispatch",
            version=find_version(db, request.version)["version"],
            concurrency=request.concurrency,
            model=request.model,
            reasoning_effort=request.reasoning_effort,
            tiny=False,
            status="running",
            started_at=precise_now(),
        )
        .returning(runs.c.run_id)
    ).scalar_one()
    return find_run(db, run_id)


@router.get("/dispatches/latest", operation_id="get_latest_dispatch")
def get_latest_dispatch(db: Database) -> Run:
    """Get the latest dispatch, with its claims, cost, time and summary."""
    run_id = db.execute(
        select(func.max(runs.c.run_id)).where(runs.c.kind == "dispatch")
    ).scalar_one()
    if run_id is None:
        raise HTTPException(404, "There has been no dispatch")
    return find_run(db, run_id)


@router.put("/runs/{run_id}/claims", operation_id="add_run_claims")
def add_run_claims(run_id: RunId, request: RunClaimsRequest, db: Database) -> Run:
    """Record the claims a run sets out to work, in the order it chose them."""
    if find_run(db, run_id).status != "running":
        raise HTTPException(409, f"Run {run_id} has already finished")
    known = set(
        db.execute(
            select(claims.c.claim_id).where(claims.c.claim_id.in_(request.claim_ids))
        ).scalars()
    )
    if missing := [c for c in request.claim_ids if c not in known]:
        raise HTTPException(404, f"Claim {missing[0]} not found")
    db.execute(delete(run_claims).where(run_claims.c.run_id == run_id))
    if request.claim_ids:
        db.execute(
            insert(run_claims),
            [
                {"run_id": run_id, "claim_id": claim_id, "position": i}
                for i, claim_id in enumerate(request.claim_ids)
            ],
        )
    return find_run(db, run_id)


@router.post("/runs/{run_id}/finish", operation_id="finish_run")
def finish_run(run_id: RunId, request: FinishRunRequest, db: Database) -> Run:
    """Finish a run, with a summary built from its records; grade an evaluation."""
    run = find_run(db, run_id)
    if run.status != "running":
        raise HTTPException(409, f"Run {run_id} has already finished")
    status = request.status
    if run.kind == "evaluation":
        grade_copies(db, run_id)
        # A copy never started, as when its round's limit ran out, means stopped
        if any(claim.status == "waiting" for claim in run.claims):
            status = "stopped"
    db.execute(
        update(runs)
        .where(runs.c.run_id == run_id)
        .values(
            status=status,
            summary=build_summary(run.claims),
            finished_at=precise_now(),
        )
    )
    return find_run(db, run_id)


@router.get("/runs/{run_id}", operation_id="get_run")
def get_run(run_id: RunId, db: Database) -> Run:
    """Get a dispatch or evaluation with its claims, cost and time."""
    return find_run(db, run_id)


def copy_id(run_id: int, claim_id: str) -> str:
    """Name an evaluation's copy of a claim, such as CLM-701001 for CLM-1001."""
    return f"CLM-{run_id}{int(claim_id.removeprefix('CLM-')):05d}"


def labelled_records(db: Connection, labelled_set: str, tiny: bool) -> list[dict]:
    """Return the records of a labelled set's claims, or just its tiny ones."""
    chosen = select(answer_key.c.claim_id).where(
        answer_key.c.labelled_set == labelled_set
    )
    if tiny:
        chosen = chosen.where(answer_key.c.tiny)
    source = claims if labelled_set == "evaluation" else held_out_claims
    rows = db.execute(
        select(source.c.record)
        .where(source.c.claim_id.in_(chosen))
        .order_by(source.c.claim_id)
    ).scalars()
    return [json.loads(record) for record in rows]


@router.post("/evaluations", operation_id="create_evaluation")
def create_evaluation(request: CreateEvaluationRequest, db: Database) -> Run:
    """Create an evaluation on a labelled set, with a waiting copy of each claim."""
    records = labelled_records(db, request.labelled_set, request.tiny)
    if request.round_id:
        # One likely to cost more than what's left of the round's limit is refused
        refuse_unaffordable(db, request.round_id, request.model, len(records))
    run_id = db.execute(
        insert(runs)
        .values(
            kind="evaluation",
            version=find_version(db, request.version)["version"],
            concurrency=request.concurrency,
            model=request.model,
            reasoning_effort=request.reasoning_effort,
            labelled_set=request.labelled_set,
            tiny=request.tiny,
            round_id=request.round_id or None,
            status="running",
            started_at=precise_now(),
        )
        .returning(runs.c.run_id)
    ).scalar_one()
    copies = [
        record | {"claim_id": copy_id(run_id, record["claim_id"])} for record in records
    ]
    db.execute(
        insert(claims),
        [
            {
                "claim_id": copy["claim_id"],
                "customer_id": copy["customer_id"],
                "record": json.dumps(copy),
                "status": "waiting",
                "failures": 0,
                "evaluation_id": run_id,
                "copy_of": record["claim_id"],
            }
            for copy, record in zip(copies, records, strict=True)
        ],
    )
    db.execute(
        insert(run_claims),
        [
            {"run_id": run_id, "claim_id": copy["claim_id"], "position": i}
            for i, copy in enumerate(copies)
        ],
    )
    return find_run(db, run_id)


def copies_to_grade(db: Connection, run_id: int) -> list[ToGrade]:
    """Return an evaluation's copies, each with the handler's decision beside the
    agent's, as the judge reads them."""
    rows = db.execute(
        select(
            claims.c.claim_id,
            answer_key.c.decision.label("handler_decision"),
            answer_key.c.reason.label("handler_reason"),
            answer_key.c.reference,
            decisions.c.decision,
            decisions.c.reason,
            decisions.c.section,
        )
        .join(answer_key, answer_key.c.claim_id == claims.c.copy_of)
        .outerjoin(decisions, decisions.c.decision_id == claims.c.decision_id)
        .where(claims.c.evaluation_id == run_id)
    ).mappings()
    return [
        ToGrade(
            claim_id=row["claim_id"],
            handler={
                "decision": row["handler_decision"],
                "reason": row["handler_reason"],
                "reference": row["reference"],
            },
            agent=None
            if row["decision"] is None
            else {
                "decision": row["decision"],
                "rationale": f"{row['reason']} ({row['section']})",
            },
        )
        for row in rows
    ]


def grade_copies(db: Connection, run_id: int) -> None:
    """Have the judge grade an evaluation's copies, keeping the grades it gave."""
    found = judge.grade_evaluation(copies_to_grade(db, run_id))
    graded = [
        {"claim_id": claim_id, "run_id": run_id, **asdict(grade)}
        for claim_id, grade in found.items()
        if grade is not None
    ]
    db.execute(delete(grades).where(grades.c.run_id == run_id))
    if graded:
        db.execute(insert(grades), graded)


def to_evaluation(db: Connection, run: Run) -> Evaluation:
    """Score an evaluation's copies against the handlers' decisions."""
    rows = db.execute(
        select(
            claims.c.claim_id,
            claims.c.copy_of,
            answer_key.c.decision.label("handler_decision"),
            answer_key.c.payout.label("handler_payout"),
            decisions.c.reason.label("agent_reason"),
            grades.c.score,
            grades.c.letter,
            grades.c.same_grounds,
            grades.c.same_section,
        )
        .join(answer_key, answer_key.c.claim_id == claims.c.copy_of)
        .outerjoin(decisions, decisions.c.decision_id == claims.c.decision_id)
        .outerjoin(grades, grades.c.claim_id == claims.c.claim_id)
        .where(claims.c.evaluation_id == run.run_id)
    ).mappings()
    by_copy = {row["claim_id"]: row for row in rows}
    found, scored = [], []
    for claim in run.claims:
        key = by_copy[claim.claim_id]
        agent = Answer(claim.decision or "refer", claim.payout or 0.0)
        handler = Answer(key["handler_decision"], key["handler_payout"])
        scored.append(Scored(agent, handler, claim.cost, claim.seconds, key["score"]))
        found.append(
            EvaluationClaim(
                claim_id=claim.claim_id,
                copy_of=key["copy_of"],
                summary=claim.summary,
                status=claim.status,
                handler_decision=key["handler_decision"],
                handler_payout=key["handler_payout"],
                agent_decision=agent.decision,
                agent_payout=agent.payout,
                reason=key["agent_reason"],
                right=is_right(agent, handler),
                mistake_cost=mistake_cost(agent, handler),
                cost=claim.cost,
                seconds=claim.seconds,
                grade=key["score"],
                letter=key["letter"],
                same_grounds=key["same_grounds"],
                same_section=key["same_section"],
            )
        )
    judge_cost = db.execute(
        select(func.coalesce(func.sum(grades.c.cost), 0.0)).where(
            grades.c.run_id == run.run_id
        )
    ).scalar_one()
    return Evaluation(
        run=run,
        measures=measure(scored, run.seconds),
        judge_cost=judge_cost,
        claims=found,
    )


@router.get("/evaluations", operation_id="list_evaluations")
def list_evaluations(db: Database) -> list[Evaluation]:
    """List the evaluations, newest first, each scored with its measures."""
    run_ids = db.execute(
        select(runs.c.run_id)
        .where(runs.c.kind == "evaluation")
        .order_by(runs.c.run_id.desc())
    ).scalars()
    return [to_evaluation(db, find_run(db, run_id)) for run_id in list(run_ids)]


@router.get("/evaluations/{run_id}", operation_id="get_evaluation")
def get_evaluation(run_id: RunId, db: Database) -> Evaluation:
    """Get one evaluation's claims beside the handlers' decisions, with its measures."""
    run = find_run(db, run_id)
    if run.kind != "evaluation":
        raise HTTPException(404, f"Evaluation {run_id} not found")
    return to_evaluation(db, run)


SERVICE_NOT_RUNNING = (
    "The agent's service isn't running. Start it with npm run dev, then try again."
)


def ask_the_agent_to_start(start: Callable[[], None]) -> dict[str, str]:
    """Ask the agent service to start a run, passing on its refusal."""
    try:
        start()
    except agent_client.Unavailable as error:
        raise HTTPException(503, SERVICE_NOT_RUNNING) from error
    except agent_client.Refused as error:
        raise HTTPException(error.status, str(error)) from error
    return {"status": "accepted"}


@router.post("/dispatch-requests", operation_id="request_dispatch", status_code=202)
def request_dispatch(request: DispatchRequest, _: SignedIn) -> dict[str, str]:
    """Ask the agent's service to start a dispatch with N claim agents at once."""
    return ask_the_agent_to_start(
        lambda: agent_client.start_dispatch(request.concurrency)
    )


@router.post("/evaluation-requests", operation_id="request_evaluation", status_code=202)
def request_evaluation(request: EvaluationRequest, _: SignedIn) -> dict[str, str]:
    """Ask the agent's service to start an evaluation on a labelled set."""
    return ask_the_agent_to_start(
        lambda: agent_client.start_evaluation(
            request.labelled_set, request.tiny, request.concurrency
        )
    )


@router.post("/runs/stop-unfinished", operation_id="stop_unfinished_runs")
def stop_unfinished_runs(db: Database) -> list[Run]:
    """Mark every run still running as stopped, as when the agent restarts."""
    stopped = db.execute(
        select(runs.c.run_id).where(runs.c.status == "running")
    ).scalars()
    found = []
    for run_id in list(stopped):
        found.append(finish_run(run_id, FinishRunRequest(status="stopped"), db))
    return found
