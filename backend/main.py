"""The UnderCover backend."""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from weakref import WeakKeyDictionary

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    FastAPI,
    HTTPException,
    Request,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Connection, RowMapping, delete, func, insert, select, update

from backend import agent_client
from backend.database import (
    MAX_CONNECTIONS,
    answer_key,
    claim_view,
    claims,
    customers,
    decisions,
    engine,
    feedback,
    handlers,
    held_out_claims,
    is_seeded,
    model_calls,
    payments,
    policies,
    reads,
    run_claims,
    runs,
    sections,
    seed,
    settings,
    steps,
    work,
)
from backend.models import (
    Claim,
    ClaimId,
    ClaimSummary,
    CreateDispatchRequest,
    CreateEvaluationRequest,
    CustomerId,
    Decision,
    DecisionRequest,
    DispatchRequest,
    DocumentName,
    EarlierDecision,
    Evaluation,
    EvaluationClaim,
    EvaluationRequest,
    FailRequest,
    Feedback,
    FinishRunRequest,
    Handler,
    Instructions,
    ModelCall,
    ModelCallRequest,
    Payment,
    PaymentRequest,
    Payout,
    PayoutRequest,
    Policy,
    PolicyId,
    PreviousClaim,
    Read,
    RerunRequest,
    Run,
    RunClaim,
    RunClaimsRequest,
    RunId,
    Section,
    SectionNumber,
    SectionTitle,
    SignOffRequest,
    StartRequest,
    Step,
    StepRequest,
    Work,
    WorkId,
    WorkRequest,
)
from backend.payout import work_out_payout
from backend.scoring import Answer, Scored, is_right, measure, mistake_cost
from backend.summary import build_summary

HERE = Path(__file__).parent
FAILURES_FOR_A_HANDLER = 2


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    """Seed the database on startup if it doesn't exist yet."""
    if not is_seeded():
        seed()
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)
router = APIRouter(prefix="/api")


@app.exception_handler(RequestValidationError)
async def refuse_invalid_request(
    _: Request, error: RequestValidationError
) -> JSONResponse:
    """Refuse an invalid request with a 422, without echoing its input back."""
    detail = [{key: e[key] for key in ("loc", "msg", "type")} for e in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


GATES: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    WeakKeyDictionary()
)


def connection_gate() -> asyncio.Semaphore:
    """Return the server's gate to its connections, one per event loop.

    A request waits at the gate without holding one of the server's threads, so
    the requests that hold the connections always have a thread to finish on.
    Waiting inside the pool instead held a thread each, and with more claim
    agents than threads every thread waited and nothing finished.
    """
    loop = asyncio.get_running_loop()
    if loop not in GATES:
        GATES[loop] = asyncio.Semaphore(MAX_CONNECTIONS)
    return GATES[loop]


async def database() -> AsyncIterator[Connection]:
    """Open the database for one request and commit if the request succeeds."""
    async with connection_gate():
        connection = await run_in_threadpool(engine().connect)
        try:
            yield connection
            await run_in_threadpool(connection.commit)
        finally:
            await run_in_threadpool(connection.close)


Database = Annotated[Connection, Depends(database)]


def now() -> str:
    """Return the current time in UTC, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def precise_now() -> str:
    """Return the current time in UTC, to the millisecond, for timing work."""
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def seconds_between(started_at: str, finished_at: str | None) -> float | None:
    """Return the seconds from one time to another, or None if not finished."""
    if finished_at is None:
        return None
    started = datetime.fromisoformat(started_at)
    return round((datetime.fromisoformat(finished_at) - started).total_seconds(), 3)


def dollars(amount: float) -> str:
    """Format an amount like $1,250.00."""
    return f"${amount:,.2f}"


def approval_limit(db: Connection) -> float:
    """Return the largest payout that can be paid without a handler's sign-off."""
    return db.execute(select(settings.c.payout_approval_limit)).scalar_one()


def find_claim(db: Connection, claim_id: str) -> RowMapping:
    """Return one claim's row, or raise a 404."""
    row = (
        db.execute(claim_view.where(claims.c.claim_id == claim_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, f"Claim {claim_id} not found")
    return row


def find_record(db: Connection, column, key: str, name: str) -> dict:
    """Return the JSON record keyed by column, or raise a 404 naming it."""
    record = db.execute(
        select(column.table.c.record).where(column == key)
    ).scalar_one_or_none()
    if record is None:
        raise HTTPException(404, f"{name} {key} not found")
    return json.loads(record)


def is_sent_back(row: RowMapping) -> bool:
    """Say whether a handler sent the claim back and the agent hasn't started it."""
    return row["status"] == "waiting" and row["feedback_count"] > 0


def workers(db: Connection) -> dict[str, str]:
    """Say which dispatch and claim agent last worked each claim."""
    rows = db.execute(
        select(work.c.claim_id, work.c.run_id, work.c.agent)
        .join(runs, runs.c.run_id == work.c.run_id)
        .where((runs.c.kind == "dispatch") & (work.c.agent > 0))
        .order_by(work.c.work_id)
    )
    return {row.claim_id: f"Dispatch {row.run_id}, agent {row.agent}" for row in rows}


def to_summary(row: RowMapping, worked_by: str | None) -> ClaimSummary:
    """Build a claim's line in the queue from its row."""
    return ClaimSummary(
        **json.loads(row["record"])
        | {
            "status": row["status"],
            "failure": row["failure"],
            "customer_name": row["customer_name"],
            "decision": row["decision"],
            "payout": row["payout"],
            "sent_back": is_sent_back(row),
            "worked_by": worked_by,
        }
    )


def earlier_decisions(
    db: Connection, claim_id: ClaimId, current: int | None
) -> list[EarlierDecision]:
    """Return a claim's replaced decisions, oldest first, each with its payment."""
    query = (
        select(
            decisions,
            payments.c.amount,
            payments.c.paid_at,
            payments.c.signed_off_by.label("paid_signed_off_by"),
            payments.c.signed_off_at.label("paid_signed_off_at"),
        )
        .select_from(
            decisions.outerjoin(
                payments, payments.c.decision_id == decisions.c.decision_id
            )
        )
        .where(decisions.c.claim_id == claim_id)
        .order_by(decisions.c.decision_id)
    )
    if current is not None:
        query = query.where(decisions.c.decision_id != current)
    rows = db.execute(query).mappings().all()
    return [
        EarlierDecision(
            **{field: row[field] for field in Decision.model_fields},
            payment=to_payment(row),
        )
        for row in rows
    ]


def to_payment(row: RowMapping) -> Payment | None:
    """Build the payment in a row that joins one, or None when it is unpaid."""
    if row["paid_at"] is None:
        return None
    return Payment(
        amount=row["amount"],
        paid_at=row["paid_at"],
        signed_off_by=row["paid_signed_off_by"],
        signed_off_at=row["paid_signed_off_at"],
    )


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


def to_claim(db: Connection, row: RowMapping) -> Claim:
    """Build a claim in full, with its decisions, payments and feedback."""
    decision = None
    if row["decision"] is not None:
        decision = Decision(**{field: row[field] for field in Decision.model_fields})
    claim_feedback = (
        db.execute(
            select(feedback)
            .where(feedback.c.claim_id == row["claim_id"])
            .order_by(feedback.c.feedback_id)
        )
        .mappings()
        .all()
    )
    claim_reads = (
        db.execute(
            select(reads, sections.c.title)
            .select_from(
                reads.join(
                    sections,
                    (sections.c.document == reads.c.document)
                    & (sections.c.number == reads.c.number),
                )
            )
            .where(reads.c.claim_id == row["claim_id"])
            .order_by(reads.c.read_id)
        )
        .mappings()
        .all()
    )
    return Claim(
        **json.loads(row["record"])
        | {
            "status": row["status"],
            "failure": row["failure"],
            "customer_name": row["customer_name"],
            "thread_id": row["thread_id"],
            "evaluation_id": row["evaluation_id"],
            "copy_of": row["copy_of"],
            "sent_back": is_sent_back(row),
            "decision": decision,
            "payment": to_payment(row),
            "amount_paid": row["amount_paid"],
            "earlier_decisions": earlier_decisions(
                db, row["claim_id"], row["decision_id"]
            ),
            "reads": [
                Read(**{field: r[field] for field in Read.model_fields})
                for r in claim_reads
            ],
            "feedback": [
                Feedback(**{field: f[field] for field in Feedback.model_fields})
                for f in claim_feedback
            ],
            "cost": model_cost(db, model_calls.c.claim_id == row["claim_id"]),
            "seconds": work_seconds(db, work.c.claim_id == row["claim_id"]),
        }
    )


def set_claim(db: Connection, claim_id: str, **values) -> None:
    """Change one claim's columns."""
    db.execute(update(claims).where(claims.c.claim_id == claim_id).values(**values))


@router.get("/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@router.get("/claims", operation_id="list_claims")
def list_claims(db: Database) -> list[ClaimSummary]:
    """List every claim in the queue, in id order, leaving out evaluation copies."""
    rows = (
        db.execute(
            claim_view.where(claims.c.evaluation_id.is_(None)).order_by(
                claims.c.claim_id
            )
        )
        .mappings()
        .all()
    )
    worked_by = workers(db)
    return [to_summary(row, worked_by.get(row["claim_id"])) for row in rows]


@router.get("/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: ClaimId, db: Database) -> Claim:
    """Get one claim in full: the story, the items claimed and the documents."""
    return to_claim(db, find_claim(db, claim_id))


@router.get("/policies/{policy_id}", operation_id="get_policy")
def get_policy(policy_id: PolicyId, db: Database) -> Policy:
    """Get a policy: the plan, add-ons, purchase date, trip and travelers."""
    return Policy(**find_record(db, policies.c.policy_id, policy_id, "Policy"))


@router.get("/customers/{customer_id}/claims", operation_id="get_claim_history")
def get_claim_history(customer_id: CustomerId, db: Database) -> list[PreviousClaim]:
    """Get a customer's earlier claims, with the outcome and the amount paid."""
    record = find_record(db, customers.c.customer_id, customer_id, "Customer")
    return [PreviousClaim(**claim) for claim in record["previous_claims"]]


@router.get("/instructions", operation_id="get_instructions")
def get_instructions() -> Instructions:
    """Get the claim agent's instructions for working a claim."""
    return Instructions(
        claim=(HERE / "instructions_claim.md").read_text(encoding="utf-8")
    )


@router.get("/documents/{document}/sections", operation_id="list_sections")
def list_sections(document: DocumentName, db: Database) -> list[SectionTitle]:
    """List the numbered sections of the policy wording or the claims manual."""
    rows = db.execute(
        select(sections.c.number, sections.c.title)
        .where(sections.c.document == document)
        .order_by(sections.c.number)
    ).mappings()
    return [SectionTitle(**row) for row in rows]


@router.get(
    "/claims/{claim_id}/documents/{document}/sections/{number}",
    operation_id="get_section",
)
def get_section(
    claim_id: ClaimId, document: DocumentName, number: SectionNumber, db: Database
) -> Section:
    """Read one section of the wording or the manual, for a claim."""
    thread_id = find_claim(db, claim_id)["thread_id"]
    row = (
        db.execute(
            select(sections).where(
                (sections.c.document == document) & (sections.c.number == number)
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, f"Section {number} of the {document} not found")
    already_read = db.execute(
        select(func.count()).where(
            (reads.c.claim_id == claim_id)
            & (reads.c.thread_id == thread_id)
            & (reads.c.document == document)
            & (reads.c.number == number)
        )
    ).scalar_one()
    if thread_id is not None and not already_read:
        db.execute(
            insert(reads).values(
                claim_id=claim_id,
                thread_id=thread_id,
                document=document,
                number=number,
                read_at=now(),
            )
        )
    return Section(**row)


@router.get("/handlers", operation_id="list_handlers")
def list_handlers(db: Database) -> list[Handler]:
    """List the claims handlers."""
    rows = db.execute(select(handlers).order_by(handlers.c.handler_id)).mappings()
    return [Handler(**row) for row in rows]


@router.post("/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: ClaimId, request: StartRequest, db: Database) -> Claim:
    """Start work on a claim that is waiting, failed or needs a handler."""
    status = find_claim(db, claim_id)["status"]
    if status not in ("waiting", "failed", "needs_handler"):
        raise HTTPException(409, f"Claim {claim_id} is not waiting or failed")
    set_claim(
        db,
        claim_id,
        status="in_progress",
        thread_id=request.thread_id,
        failure=None,
        **({"failures": 0} if status == "needs_handler" else {}),
    )
    return to_claim(db, find_claim(db, claim_id))


@router.post("/claims/{claim_id}/failure", operation_id="fail_claim")
def fail_claim(claim_id: ClaimId, request: FailRequest, db: Database) -> Claim:
    """Record that the agent's run on a claim failed, so it is tried again."""
    claim = find_claim(db, claim_id)
    if claim["status"] != "in_progress":
        raise HTTPException(409, f"Claim {claim_id} is not in progress")
    if claim["decision_id"] is not None:
        raise HTTPException(409, f"Claim {claim_id} has been decided")
    failures = db.execute(
        select(claims.c.failures).where(claims.c.claim_id == claim_id)
    ).scalar_one() + int(request.counts)
    set_claim(
        db,
        claim_id,
        failures=failures,
        status="needs_handler" if failures >= FAILURES_FOR_A_HANDLER else "failed",
        failure=request.error,
    )
    return to_claim(db, find_claim(db, claim_id))


@router.post("/claims/{claim_id}/steps", operation_id="record_step")
def record_step(claim_id: ClaimId, request: StepRequest, db: Database) -> Step:
    """Record one step of the agent's work on a claim."""
    thread_id = find_claim(db, claim_id)["thread_id"]
    if thread_id is None:
        raise HTTPException(409, f"Claim {claim_id} has not been started")
    row = (
        db.execute(
            insert(steps)
            .values(
                claim_id=claim_id,
                thread_id=thread_id,
                kind=request.kind,
                content=request.content,
                created_at=now(),
            )
            .returning(steps)
        )
        .mappings()
        .one()
    )
    return Step(**row)


@router.get("/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: ClaimId, db: Database) -> list[Step]:
    """List the steps of the agent's work on a claim, in order."""
    find_claim(db, claim_id)
    rows = db.execute(
        select(steps).where(steps.c.claim_id == claim_id).order_by(steps.c.step_id)
    ).mappings()
    return [Step(**row) for row in rows]


@router.post("/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: ClaimId, request: DecisionRequest, db: Database) -> Claim:
    """Record the decision on a claim; an approval over the limit waits for sign-off."""
    claim = find_claim(db, claim_id)
    payout = round(request.payout, 2)
    if claim["decision_id"] is not None:
        if (claim["decision"], claim["payout"]) == (request.decision, payout):
            return to_claim(db, claim)
        raise HTTPException(409, f"Claim {claim_id} has already been decided")
    if claim["status"] != "in_progress":
        raise HTTPException(409, f"Claim {claim_id} is not in progress")
    held = request.decision == "approve" and payout > approval_limit(db)
    decision_id = db.execute(
        insert(decisions)
        .values(
            claim_id=claim_id,
            decision=request.decision,
            payout=payout,
            section=request.section,
            reason=request.reason,
            decided_at=now(),
        )
        .returning(decisions.c.decision_id)
    ).scalar_one()
    set_claim(
        db,
        claim_id,
        status="waiting_for_sign_off" if held else "decided",
        decision_id=decision_id,
        failures=0,
    )
    return to_claim(db, find_claim(db, claim_id))


def run_or_none(db: Connection, run_id: int) -> int | None:
    """Return the run's id, or None for 0, raising a 404 for an unknown run."""
    if run_id == 0:
        return None
    find_run(db, run_id)
    return run_id


def current_thread(db: Connection, claim_id: str) -> str:
    """Return the thread the agent is working a claim on, or raise a 409."""
    thread_id = find_claim(db, claim_id)["thread_id"]
    if thread_id is None:
        raise HTTPException(409, f"Claim {claim_id} has not been started")
    return thread_id


@router.post("/claims/{claim_id}/model-calls", operation_id="record_model_call")
def record_model_call(
    claim_id: ClaimId, request: ModelCallRequest, db: Database
) -> ModelCall:
    """Record one model call's tokens and cost on a claim, with its run."""
    thread_id = current_thread(db, claim_id)
    row = (
        db.execute(
            insert(model_calls)
            .values(
                claim_id=claim_id,
                run_id=run_or_none(db, request.run_id),
                thread_id=thread_id,
                model=request.model,
                input_tokens=request.input_tokens,
                output_tokens=request.output_tokens,
                cost=request.cost,
                created_at=now(),
            )
            .returning(model_calls)
        )
        .mappings()
        .one()
    )
    return ModelCall(**{field: row[field] for field in ModelCall.model_fields})


def to_work(row: RowMapping) -> Work:
    return Work(
        **{field: row[field] for field in Work.model_fields if field != "seconds"},
        seconds=seconds_between(row["started_at"], row["finished_at"]),
    )


@router.post("/claims/{claim_id}/work", operation_id="start_work")
def start_work(claim_id: ClaimId, request: WorkRequest, db: Database) -> Work:
    """Record that the agent has started a stretch of work on a claim."""
    thread_id = current_thread(db, claim_id)
    row = (
        db.execute(
            insert(work)
            .values(
                claim_id=claim_id,
                run_id=run_or_none(db, request.run_id),
                thread_id=thread_id,
                agent=request.agent,
                started_at=precise_now(),
            )
            .returning(work)
        )
        .mappings()
        .one()
    )
    return to_work(row)


@router.post("/work/{work_id}/finish", operation_id="finish_work")
def finish_work(work_id: WorkId, db: Database) -> Work:
    """Record that a stretch of the agent's work on a claim has ended."""
    row = (
        db.execute(select(work).where(work.c.work_id == work_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, f"Work {work_id} not found")
    if row["finished_at"] is not None:
        raise HTTPException(409, f"Work {work_id} has already finished")
    finished = (
        db.execute(
            update(work)
            .where(work.c.work_id == work_id)
            .values(finished_at=precise_now())
            .returning(work)
        )
        .mappings()
        .one()
    )
    return to_work(finished)


@router.post("/claims/{claim_id}/payout", operation_id="calculate_payout")
def calculate_payout(claim_id: ClaimId, request: PayoutRequest, db: Database) -> Payout:
    """Work out the payout on a claim with UnderCover's payout rules."""
    policy_id = json.loads(find_claim(db, claim_id)["record"])["policy_id"]
    return work_out_payout(
        find_record(db, policies.c.policy_id, policy_id, "Policy"),
        request.benefit,
        request.lines,
        request.paid_by_others,
        approval_limit(db),
    )


def top_up(claim: RowMapping) -> float:
    """Return what is left to pay on an approval, after everything paid before."""
    return round(claim["payout"] - claim["amount_paid"], 2)


def find_handler(db: Connection, handler_id: str) -> Handler:
    """Return one handler, or raise a 404."""
    row = (
        db.execute(select(handlers).where(handlers.c.handler_id == handler_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, f"Handler {handler_id} not found")
    return Handler(**row)


@router.post("/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: ClaimId, request: PaymentRequest, db: Database) -> Claim:
    """Pay an approval what is left to pay, once any sign-off it needs is given."""
    claim = find_claim(db, claim_id)
    amount = round(request.amount, 2)
    if claim["decision"] != "approve":
        raise HTTPException(409, f"Claim {claim_id} has not been approved")
    if claim["paid_at"] is not None:
        if amount == claim["amount"]:
            return to_claim(db, claim)
        raise HTTPException(409, f"Claim {claim_id} has already been paid")
    left = top_up(claim)
    if left <= 0:
        raise HTTPException(
            409,
            f"Claim {claim_id} has already been paid {dollars(claim['amount_paid'])}",
        )
    if claim["payout"] > approval_limit(db) and claim["signed_off_at"] is None:
        raise HTTPException(
            403,
            f"A payout over {dollars(approval_limit(db))} needs a handler's sign-off",
        )
    if amount != left:
        message = f"The amount must be the approved payout of {dollars(left)}"
        if claim["amount_paid"]:
            message = (
                f"The amount must be {dollars(left)}: the approved payout of"
                f" {dollars(claim['payout'])} less the"
                f" {dollars(claim['amount_paid'])} already paid"
            )
        raise HTTPException(422, message)
    db.execute(
        insert(payments).values(
            decision_id=claim["decision_id"],
            claim_id=claim_id,
            amount=left,
            paid_at=now(),
            signed_off_by=claim["signed_off_by"],
            signed_off_at=claim["signed_off_at"],
        )
    )
    set_claim(db, claim_id, status="decided")
    return to_claim(db, find_claim(db, claim_id))


def refuse_a_copy(claim: RowMapping) -> None:
    """Refuse a handler's action on an evaluation's copy, which nobody handles."""
    if claim["evaluation_id"] is not None:
        raise HTTPException(
            409,
            f"Claim {claim['claim_id']} is a copy in evaluation"
            f" {claim['evaluation_id']}, which nobody signs off or sends back",
        )


@router.post("/claims/{claim_id}/sign-off", operation_id="sign_off_claim")
def sign_off_claim(
    claim_id: ClaimId,
    request: SignOffRequest,
    db: Database,
    background_tasks: BackgroundTasks,
) -> Claim:
    """Sign off a held payout as a handler, so the agent picks the claim up and pays."""
    claim = find_claim(db, claim_id)
    refuse_a_copy(claim)
    if claim["status"] != "waiting_for_sign_off":
        raise HTTPException(409, f"Claim {claim_id} is not waiting for sign-off")
    handler = find_handler(db, request.handler_id)
    if not handler.can_approve_over_limit:
        raise HTTPException(
            403,
            f"{handler.name} can't sign off payouts over {dollars(approval_limit(db))}",
        )
    db.execute(
        update(decisions)
        .where(decisions.c.decision_id == claim["decision_id"])
        .values(signed_off_by=handler.name, signed_off_at=now())
    )
    if top_up(claim) <= 0:
        set_claim(db, claim_id, status="decided")
        return to_claim(db, find_claim(db, claim_id))
    set_claim(db, claim_id, status="in_progress")
    db.commit()
    background_tasks.add_task(agent_client.resume_claim, claim_id)
    return to_claim(db, find_claim(db, claim_id))


@router.post("/claims/{claim_id}/rerun", operation_id="request_rerun")
def request_rerun(claim_id: ClaimId, request: RerunRequest, db: Database) -> Claim:
    """Send a decided claim back to the queue with a handler's feedback."""
    claim = find_claim(db, claim_id)
    refuse_a_copy(claim)
    if claim["status"] not in ("decided", "waiting_for_sign_off"):
        raise HTTPException(409, f"Claim {claim_id} has not been decided")
    handler = find_handler(db, request.handler_id)
    db.execute(
        insert(feedback).values(
            claim_id=claim_id,
            handler_id=handler.handler_id,
            handler_name=handler.name,
            text=request.feedback,
            created_at=now(),
        )
    )
    set_claim(db, claim_id, status="waiting", decision_id=None)
    return to_claim(db, find_claim(db, claim_id))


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
    """Finish a run, with a summary built from the records of its claims."""
    run = find_run(db, run_id)
    if run.status != "running":
        raise HTTPException(409, f"Run {run_id} has already finished")
    db.execute(
        update(runs)
        .where(runs.c.run_id == run_id)
        .values(
            status=request.status,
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
    run_id = db.execute(
        insert(runs)
        .values(
            kind="evaluation",
            concurrency=request.concurrency,
            model=request.model,
            reasoning_effort=request.reasoning_effort,
            labelled_set=request.labelled_set,
            tiny=request.tiny,
            status="running",
            started_at=precise_now(),
        )
        .returning(runs.c.run_id)
    ).scalar_one()
    records = labelled_records(db, request.labelled_set, request.tiny)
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


def to_evaluation(db: Connection, run: Run) -> Evaluation:
    """Score an evaluation's copies against the handlers' decisions."""
    rows = db.execute(
        select(
            claims.c.claim_id,
            claims.c.copy_of,
            answer_key.c.decision.label("handler_decision"),
            answer_key.c.payout.label("handler_payout"),
            decisions.c.reason.label("agent_reason"),
        )
        .join(answer_key, answer_key.c.claim_id == claims.c.copy_of)
        .outerjoin(decisions, decisions.c.decision_id == claims.c.decision_id)
        .where(claims.c.evaluation_id == run.run_id)
    ).mappings()
    by_copy = {row["claim_id"]: row for row in rows}
    found, scored = [], []
    for claim in run.claims:
        key = by_copy[claim.claim_id]
        agent = Answer(claim.decision or "refer", claim.payout or 0.0)
        handler = Answer(key["handler_decision"], key["handler_payout"])
        scored.append(Scored(agent, handler, claim.cost, claim.seconds))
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
            )
        )
    return Evaluation(run=run, measures=measure(scored, run.seconds), claims=found)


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
def request_dispatch(request: DispatchRequest) -> dict[str, str]:
    """Ask the agent's service to start a dispatch with N claim agents at once."""
    return ask_the_agent_to_start(
        lambda: agent_client.start_dispatch(request.concurrency)
    )


@router.post("/evaluation-requests", operation_id="request_evaluation", status_code=202)
def request_evaluation(request: EvaluationRequest) -> dict[str, str]:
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


app.include_router(router)
