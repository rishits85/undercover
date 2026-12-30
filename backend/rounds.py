"""The improver's rounds: their proposals, the recipe, the verdicts and what the
improver reads.

The dashboard starts and stops a round, and approves or rejects a proposal, as a
handler who can sign off over the limit; the backend passes a start or a decision
to the agent's service and records nothing of its own. The service records the
round as it goes. A version the improver proposes exists only once a handler
approves it, and the backend keeps it or rolls it back by the rule. A round
stopped or finished records nothing more.
"""

import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Connection, RowMapping, func, insert, select, update

from backend import agent_client
from backend.auth import senior_handler
from backend.connection import Database, now
from backend.database import (
    agent_versions,
    answer_key,
    improver_calls,
    proposals,
    recipes,
    rounds,
    runs,
)
from backend.diffs import describe_change, diff_lines
from backend.models import (
    BesideHandler,
    ChangeProposal,
    Evaluation,
    FromProposal,
    Handler,
    ImproverCallRequest,
    Proposal,
    ProposalDecision,
    ProposalId,
    RecipeProposal,
    RecipeVersion,
    RecordedDecision,
    Round,
    RoundFailure,
    RoundId,
    RoundView,
    Scores,
    StageRequest,
    StartRoundRequest,
)
from backend.runs import ask_the_agent_to_start, find_run, to_evaluation
from backend.settings import allowed_models, current_settings, settings_version
from backend.spending import (
    CLOSED,
    find_round,
    refuse_unless_open,
    spending_left,
    spent,
)
from backend.verdict import RULE, keep_or_roll_back
from backend.version_scores import version_scores
from backend.versions import current_version, find_version, to_configuration

IMPROVER = "Improver"
INSTRUCTIONS = Path(__file__).parent / "instructions_improver.md"
WORKING = ("first_evaluations", "improving", "evaluating", "verdict")
FIRST_EVALUATIONS = {"evaluation": 1, "held_out": 2}
WEAKEST = 5

router = APIRouter(prefix="/api")

Senior = Annotated[Handler, Depends(senior_handler("start or stop a round"))]
Approver = Annotated[
    Handler, Depends(senior_handler("approve or reject the improver's proposals"))
]


# Reading rounds, proposals and recipes


def scores_from(text: str | None) -> Scores | None:
    return Scores.model_validate_json(text) if text else None


def find_recipe(db: Connection, version: int) -> RowMapping:
    return (
        db.execute(select(recipes).where(recipes.c.version == version)).mappings().one()
    )


def current_recipe(db: Connection) -> int:
    return db.execute(select(func.max(recipes.c.version))).scalar_one()


def find_proposal(db: Connection, proposal_id: int) -> RowMapping:
    """Return one proposal's row, or raise a 404."""
    row = (
        db.execute(select(proposals).where(proposals.c.proposal_id == proposal_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, f"Proposal {proposal_id} not found")
    return row


def to_proposal(db: Connection, row: RowMapping, round_row: RowMapping) -> Proposal:
    """A proposal, with what it changes from the round's version or recipe."""
    arguments = json.loads(row["arguments"])
    common = {
        "proposal_id": row["proposal_id"],
        "round_id": row["round_id"],
        "kind": row["kind"],
        "status": row["status"],
        "reason": arguments["reason"],
        "proposed_at": row["proposed_at"],
        "decided_by": row["decided_by"],
        "decided_at": row["decided_at"],
        "message": row["message"],
    }
    if row["kind"] == "change":
        base = find_version(db, round_row["base_version"])
        return Proposal(
            **common,
            instructions=arguments["instructions"],
            model=arguments["model"],
            reasoning_effort=arguments["reasoning_effort"],
            recipe=None,
            model_before=base["model"],
            effort_before=base["reasoning_effort"],
            diff=diff_lines(base["instructions"], arguments["instructions"]),
        )
    before = find_recipe(db, round_row["recipe_version"])["text"]
    return Proposal(
        **common,
        instructions=None,
        model=None,
        reasoning_effort=None,
        recipe=arguments["recipe"],
        model_before=None,
        effort_before=None,
        diff=diff_lines(before, arguments["recipe"]),
    )


def evaluations_needed(db: Connection, version: int) -> dict[str, int]:
    """The whole-set evaluations a version still needs before a round can judge it."""
    scores = version_scores(db, version)
    runs_had = {
        "evaluation": scores.evaluation.runs if scores.evaluation else 0,
        "held_out": scores.held_out.runs if scores.held_out else 0,
    }
    return {
        name: max(0, wanted - runs_had[name])
        for name, wanted in FIRST_EVALUATIONS.items()
    }


def to_round(db: Connection, row: RowMapping) -> Round:
    """A round with its settings, scores, cost, evaluations and proposals."""
    round_id = row["round_id"]
    evaluations = db.execute(
        select(runs.c.run_id).where(runs.c.round_id == round_id).order_by(runs.c.run_id)
    ).scalars()
    found = db.execute(
        select(proposals)
        .where(proposals.c.round_id == round_id)
        .order_by(proposals.c.proposal_id)
    ).mappings()
    return Round(
        round_id=round_id,
        thread_id=row["thread_id"],
        recipe_version=row["recipe_version"],
        settings=settings_version(db, row["settings_id"]),
        base_version=row["base_version"],
        stage=row["stage"],
        progress=row["progress"],
        version_tried=row["version_tried"],
        reason=row["reason"],
        held_out_before=scores_from(row["held_out_before"]),
        held_out_after=scores_from(row["held_out_after"]),
        verdict=row["verdict"],
        why=row["why"],
        started_by=row["started_by"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        stopped_by=row["stopped_by"],
        cost=spent(db, round_id),
        spending_left=spending_left(db, row),
        evaluations_needed=evaluations_needed(db, row["base_version"]),
        evaluations=list(evaluations),
        proposals=[to_proposal(db, p, row) for p in found],
    )


def open_round(db: Connection) -> int | None:
    """Return the round that is open, if one is."""
    return db.execute(
        select(rounds.c.round_id).where(rounds.c.stage.not_in(CLOSED))
    ).scalar_one_or_none()


def working_round(db: Connection, round_id: int) -> RowMapping:
    """Return a round that is still open, refusing a finished or stopped one."""
    row = find_round(db, round_id)
    refuse_unless_open(row)
    return row


def set_round(db: Connection, round_id: int, **values) -> None:
    db.execute(update(rounds).where(rounds.c.round_id == round_id).values(**values))


@router.get("/rounds", operation_id="list_rounds")
def list_rounds(db: Database) -> list[Round]:
    """List the improver's rounds, newest first."""
    rows = db.execute(select(rounds).order_by(rounds.c.round_id.desc())).mappings()
    return [to_round(db, row) for row in list(rows)]


@router.get("/rounds/{round_id}", operation_id="get_round")
def get_round(round_id: RoundId, db: Database) -> Round:
    """Get one of the improver's rounds, with where it has got to."""
    return to_round(db, find_round(db, round_id))


@router.get("/recipes", operation_id="list_recipes")
def list_recipes(db: Database) -> list[RecipeVersion]:
    """List the improver's recipe in versions, newest first, each with its diff."""
    rows = list(
        db.execute(select(recipes).order_by(recipes.c.version.desc())).mappings()
    )
    texts = {row["version"]: row["text"] for row in rows}
    newest = rows[0]["version"]
    return [
        RecipeVersion(
            **row,
            current=row["version"] == newest,
            diff=diff_lines(texts[row["version"] - 1], row["text"])
            if row["version"] > 1
            else [],
        )
        for row in rows
    ]


# What a handler does on the Improvement page


@router.post("/round-requests", operation_id="request_round", status_code=202)
def request_round(handler: Senior, db: Database) -> dict[str, str]:
    """Ask the agent's service to start a round of the improver."""
    if (open_id := open_round(db)) is not None:
        raise HTTPException(409, f"Round {open_id} is open")
    return ask_the_agent_to_start(lambda: agent_client.start_round(handler.name))


def stop(db: Connection, row: RowMapping, by: str) -> None:
    """Stop a round: a version on trial is stopped, and so is a waiting proposal."""
    set_round(db, row["round_id"], stage="stopped", stopped_by=by, finished_at=now())
    if row["version_tried"] is not None and row["verdict"] is None:
        db.execute(
            update(agent_versions)
            .where(agent_versions.c.version == row["version_tried"])
            .values(status="stopped")
        )
    db.execute(
        update(proposals)
        .where(
            (proposals.c.round_id == row["round_id"])
            & (proposals.c.status == "waiting")
        )
        .values(status="withdrawn")
    )


@router.post("/rounds/{round_id}/stop", operation_id="stop_round")
def stop_round(round_id: RoundId, handler: Senior, db: Database) -> Round:
    """Stop a round that is open, keeping its verdict if it has one."""
    row = working_round(db, round_id)
    stop(db, row, handler.name)
    db.commit()
    agent_client.stop_round(round_id)
    return to_round(db, find_round(db, round_id))


@router.post(
    "/proposals/{proposal_id}/decision", operation_id="decide_proposal", status_code=202
)
def decide_proposal(
    proposal_id: ProposalId, request: ProposalDecision, handler: Approver, db: Database
) -> dict[str, str]:
    """Approve or reject one of the improver's proposals, through the agent."""
    row = find_proposal(db, proposal_id)
    working_round(db, row["round_id"])
    if row["status"] != "waiting":
        raise HTTPException(409, f"Proposal {proposal_id} isn't waiting for a decision")
    return ask_the_agent_to_start(
        lambda: agent_client.decide_proposal(
            proposal_id, request.decision, request.message, handler.name
        )
    )


# What the agent's service records as a round goes on


@router.post("/rounds", operation_id="create_round")
def create_round(request: StartRoundRequest, db: Database) -> Round:
    """Create a round on the current version, recipe and settings."""
    if (open_id := open_round(db)) is not None:
        raise HTTPException(409, f"Round {open_id} is open")
    round_id = db.execute(
        insert(rounds)
        .values(
            thread_id="",
            recipe_version=current_recipe(db),
            settings_id=current_settings(db).settings_id,
            base_version=current_version(db),
            stage="first_evaluations",
            progress=0,
            started_by=request.started_by,
            started_at=now(),
        )
        .returning(rounds.c.round_id)
    ).scalar_one()
    # A thread of its own, so a reseed never meets an old round's checkpoints
    set_round(db, round_id, thread_id=f"round-{round_id}-{now()}")
    return to_round(db, find_round(db, round_id))


@router.post("/rounds/{round_id}/stage", operation_id="record_round_stage")
def record_round_stage(round_id: RoundId, request: StageRequest, db: Database) -> Round:
    """Record where a round has got to, such as its evaluations 2 of 3."""
    working_round(db, round_id)
    set_round(db, round_id, stage=request.stage, progress=request.progress)
    return to_round(db, find_round(db, round_id))


def refuse_a_second_proposal(db: Connection, round_id: int) -> None:
    waiting = db.execute(
        select(proposals.c.proposal_id).where(
            (proposals.c.round_id == round_id) & (proposals.c.status == "waiting")
        )
    ).scalar_one_or_none()
    if waiting is not None:
        raise HTTPException(409, f"Proposal {waiting} is already waiting for a handler")


def add_proposal(
    db: Connection, round_id: int, kind: str, arguments: dict[str, str], refusal: str
) -> Proposal:
    """Record a proposal, waiting for a handler, or refused with the reason."""
    proposal_id = db.execute(
        insert(proposals)
        .values(
            round_id=round_id,
            kind=kind,
            arguments=json.dumps(arguments),
            status="refused" if refusal else "waiting",
            proposed_at=now(),
            decided_by=IMPROVER if refusal else None,
            decided_at=now() if refusal else None,
            message=refusal or None,
        )
        .returning(proposals.c.proposal_id)
    ).scalar_one()
    if not refusal:
        stage = "waiting_for_change" if kind == "change" else "waiting_for_recipe"
        set_round(db, round_id, stage=stage, progress=0)
    return to_proposal(db, find_proposal(db, proposal_id), find_round(db, round_id))


def outside_the_models_allowed(model: str, effort: str) -> str:
    """Say why a model and effort can't be used, or "" if they can."""
    efforts = {m.model: m.reasoning_efforts for m in allowed_models()}
    if effort in efforts.get(model, []):
        return ""
    return f"{model} at {effort} isn't allowed. Choose from the models allowed."


@router.post(
    "/rounds/{round_id}/change-proposals", operation_id="record_change_proposal"
)
def record_change_proposal(
    round_id: RoundId, request: ChangeProposal, db: Database
) -> Proposal:
    """Record the improver's proposed change, refused if outside the models allowed."""
    working_round(db, round_id)
    refuse_a_second_proposal(db, round_id)
    refusal = outside_the_models_allowed(request.model, request.reasoning_effort)
    return add_proposal(db, round_id, "change", request.model_dump(), refusal)


@router.post(
    "/rounds/{round_id}/recipe-proposals", operation_id="record_recipe_proposal"
)
def record_recipe_proposal(
    round_id: RoundId, request: RecipeProposal, db: Database
) -> Proposal:
    """Record the improver's proposed recipe, to wait for a handler."""
    working_round(db, round_id)
    refuse_a_second_proposal(db, round_id)
    return add_proposal(db, round_id, "recipe", request.model_dump(), "")


@router.post(
    "/proposals/{proposal_id}/decided", operation_id="record_proposal_decision"
)
def record_proposal_decision(
    proposal_id: ProposalId, request: RecordedDecision, db: Database
) -> Proposal:
    """Record a handler's decision on a proposal, before the improver goes on."""
    row = find_proposal(db, proposal_id)
    round_row = working_round(db, row["round_id"])
    if row["status"] != "waiting":
        raise HTTPException(409, f"Proposal {proposal_id} isn't waiting for a decision")
    db.execute(
        update(proposals)
        .where(proposals.c.proposal_id == proposal_id)
        .values(
            status="approved" if request.decision == "approve" else "rejected",
            decided_by=request.handler,
            decided_at=now(),
            message=request.message.strip() or None,
        )
    )
    set_round(db, row["round_id"], stage="improving", progress=0)
    return to_proposal(db, find_proposal(db, proposal_id), round_row)


def approved(db: Connection, round_id: int, proposal_id: int, kind: str) -> RowMapping:
    """Return a round's approved proposal of a kind, refusing any other."""
    row = find_proposal(db, proposal_id)
    if (row["round_id"], row["kind"], row["status"]) != (round_id, kind, "approved"):
        raise HTTPException(
            409, f"Proposal {proposal_id} isn't an approved {kind} in round {round_id}"
        )
    return row


def what_changed(base: RowMapping, arguments: dict[str, str]) -> str:
    """Say how a version differs from the one it changes."""
    said = [describe_change(base["instructions"], arguments["instructions"])]
    before = (base["model"], base["reasoning_effort"])
    after = (arguments["model"], arguments["reasoning_effort"])
    if after != before:
        said.append(f"{after[0]} at {after[1]}, was {before[0]} at {before[1]}")
    return "; ".join(said)


@router.post("/rounds/{round_id}/versions", operation_id="create_version")
def create_version(round_id: RoundId, request: FromProposal, db: Database) -> Round:
    """Make a round's approved change a new version, on trial until the verdict."""
    row = working_round(db, round_id)
    if row["version_tried"] is not None:
        raise HTTPException(
            409, f"Round {round_id} has already tried version {row['version_tried']}"
        )
    proposal = approved(db, round_id, request.proposal_id, "change")
    arguments = json.loads(proposal["arguments"])
    base = find_version(db, row["base_version"])
    version = db.execute(select(func.max(agent_versions.c.version))).scalar_one() + 1
    db.execute(
        insert(agent_versions).values(
            version=version,
            instructions=arguments["instructions"],
            model=arguments["model"],
            reasoning_effort=arguments["reasoning_effort"],
            what_changed=what_changed(base, arguments),
            reason=arguments["reason"],
            proposed_by=IMPROVER,
            approved_by=proposal["decided_by"],
            approved_at=proposal["decided_at"],
            round_id=round_id,
            base_version=row["base_version"],
            status="on_trial",
        )
    )
    set_round(db, round_id, version_tried=version, reason=arguments["reason"])
    return to_round(db, find_round(db, round_id))


@router.post("/rounds/{round_id}/recipes", operation_id="create_recipe")
def create_recipe(round_id: RoundId, request: FromProposal, db: Database) -> Round:
    """Make a round's approved recipe the improver's new recipe."""
    working_round(db, round_id)
    made = db.execute(
        select(recipes.c.version).where(recipes.c.round_id == round_id)
    ).scalar_one_or_none()
    if made is not None:
        raise HTTPException(409, f"Round {round_id} has already made recipe {made}")
    proposal = approved(db, round_id, request.proposal_id, "recipe")
    arguments = json.loads(proposal["arguments"])
    db.execute(
        insert(recipes).values(
            version=current_recipe(db) + 1,
            text=arguments["recipe"],
            reason=arguments["reason"],
            approved_by=proposal["decided_by"],
            approved_at=proposal["decided_at"],
            round_id=round_id,
        )
    )
    return to_round(db, find_round(db, round_id))


@router.post("/rounds/{round_id}/verdict", operation_id="decide_round_verdict")
def decide_round_verdict(round_id: RoundId, db: Database) -> Round:
    """Keep or roll back a round's new version by the rule, on the held-out set."""
    row = working_round(db, round_id)
    version = row["version_tried"]
    if version is None or row["verdict"] is not None:
        raise HTTPException(
            409, f"Round {round_id} has no version waiting for a verdict"
        )
    before = version_scores(db, row["base_version"]).held_out
    trial = version_scores(db, version)
    complete = not any(evaluations_needed(db, version).values())
    keep, why = keep_or_roll_back(
        trial.held_out if complete else None,
        before,
        settings_version(db, row["settings_id"]),
    )
    set_round(
        db,
        round_id,
        stage="verdict",
        progress=0,
        held_out_before=before.model_dump_json() if before else None,
        held_out_after=trial.held_out.model_dump_json() if trial.held_out else None,
        verdict="kept" if keep else "rolled_back",
        why=why,
    )
    db.execute(
        update(agent_versions)
        .where(agent_versions.c.version == version)
        .values(status="kept" if keep else "rolled_back")
    )
    return to_round(db, find_round(db, round_id))


@router.post("/rounds/{round_id}/finish", operation_id="finish_round")
def finish_round(round_id: RoundId, db: Database) -> Round:
    """Finish a round once the improver has done its work."""
    row = working_round(db, round_id)
    if row["version_tried"] is not None and row["verdict"] is None:
        stop(db, row, IMPROVER)
        return to_round(db, find_round(db, round_id))
    set_round(db, round_id, stage="finished", progress=0, finished_at=now())
    return to_round(db, find_round(db, round_id))


@router.post("/rounds/{round_id}/model-calls", operation_id="record_improver_call")
def record_improver_call(
    round_id: RoundId, request: ImproverCallRequest, db: Database
) -> dict[str, float]:
    """Record one of the improver's model calls, with its tokens and cost."""
    row = working_round(db, round_id)
    db.execute(
        insert(improver_calls).values(
            round_id=round_id, created_at=now(), **request.model_dump()
        )
    )
    return {"spent": spent(db, round_id), "spending_left": spending_left(db, row)}


@router.get("/rounds/{round_id}/instructions", operation_id="get_improver_instructions")
def get_improver_instructions(round_id: RoundId, db: Database) -> dict[str, str]:
    """Get the improver's instructions for a round, around the recipe it follows."""
    row = find_round(db, round_id)
    recipe = find_recipe(db, row["recipe_version"])["text"]
    text = INSTRUCTIONS.read_text(encoding="utf-8")
    return {"instructions": text.replace("{recipe}", recipe.strip())}


@router.post("/rounds/{round_id}/failure", operation_id="fail_round")
def fail_round(round_id: RoundId, request: RoundFailure, db: Database) -> Round:
    """Stop a round the improver couldn't carry on, saying why."""
    row = working_round(db, round_id)
    stop(db, row, IMPROVER)
    set_round(db, round_id, why=request.error)
    return to_round(db, find_round(db, round_id))


@router.post("/rounds/stop-working", operation_id="stop_working_rounds")
def stop_working_rounds(db: Database) -> list[Round]:
    """Stop every round a restart caught at work; one waiting for a handler waits on."""
    rows = list(
        db.execute(select(rounds).where(rounds.c.stage.in_(WORKING))).mappings()
    )
    for row in rows:
        stop(db, row, "A restart")
    return [to_round(db, find_round(db, row["round_id"])) for row in rows]


# What the improver reads


def latest_evaluation_set_run(db: Connection, version: int) -> Evaluation | None:
    """The version's latest finished evaluation of the whole evaluation set."""
    run_id = db.execute(
        select(func.max(runs.c.run_id)).where(
            (runs.c.kind == "evaluation")
            & (runs.c.version == version)
            & (runs.c.labelled_set == "evaluation")
            & ~runs.c.tiny
            & (runs.c.status == "finished")
        )
    ).scalar_one()
    return None if run_id is None else to_evaluation(db, find_run(db, run_id))


def beside_handlers(db: Connection, evaluation: Evaluation) -> list[BesideHandler]:
    """Each claim of an evaluation-set run beside the handler's decision and reason.

    The handlers' reasons are read for the evaluation set only, never the held-out set.
    """
    key = {
        row["claim_id"]: row
        for row in db.execute(
            select(answer_key).where(answer_key.c.labelled_set == "evaluation")
        ).mappings()
    }
    return [
        BesideHandler(
            claim_id=claim.copy_of,
            summary=claim.summary,
            agent={
                "decision": claim.agent_decision,
                "payout": claim.agent_payout,
                "reason": claim.reason,
            },
            handler={
                "decision": key[claim.copy_of]["decision"],
                "payout": key[claim.copy_of]["payout"],
                "reason": key[claim.copy_of]["reason"],
                "reference": key[claim.copy_of]["reference"],
            },
            judge={
                "grade": claim.grade,
                "letter": claim.letter,
                "same_grounds": claim.same_grounds,
                "same_section": claim.same_section,
            },
        )
        for claim in evaluation.claims
    ]


def earlier_round(db: Connection, row: RowMapping) -> dict[str, object]:
    tried = find_version(db, row["version_tried"]) if row["version_tried"] else None
    return {
        "round": row["round_id"],
        "recipe_version": row["recipe_version"],
        "version_tried": row["version_tried"],
        "model": tried["model"] if tried else None,
        "reasoning_effort": tried["reasoning_effort"] if tried else None,
        "reason": row["reason"],
        "verdict": row["verdict"],
        "why": row["why"],
        "held_out_before": json.loads(row["held_out_before"] or "null"),
        "held_out_after": json.loads(row["held_out_after"] or "null"),
    }


@router.get("/rounds/{round_id}/view", operation_id="get_round_view")
def get_round_view(round_id: RoundId, db: Database) -> RoundView:
    """Get what the improver reads: nothing from the held-out set but its scores."""
    row = find_round(db, round_id)
    version = row["base_version"]
    settings = settings_version(db, row["settings_id"])
    latest = latest_evaluation_set_run(db, version)
    claims = beside_handlers(db, latest) if latest else []
    right = {c.copy_of for c in latest.claims if c.right} if latest else set()
    wrong = [c for c in claims if c.claim_id not in right]
    graded = sorted(
        (c for c in claims if c.claim_id in right and c.judge["grade"] is not None),
        key=lambda c: float(c.judge["grade"] or 0),
    )
    earlier = db.execute(
        select(rounds).where(rounds.c.round_id < round_id).order_by(rounds.c.round_id)
    ).mappings()
    return RoundView(
        current_version=to_configuration(find_version(db, version)),
        scores=version_scores(db, version),
        wrong=wrong,
        explained_least_well=graded[:WEAKEST],
        earlier_rounds=[earlier_round(db, r) for r in list(earlier)],
        objectives_on_the_held_out_set=settings.objectives,
        noise=settings.noise,
        tolerance=settings.tolerance,
        rule=RULE,
        spending_left=spending_left(db, row),
        models_allowed=allowed_models(),
    )
