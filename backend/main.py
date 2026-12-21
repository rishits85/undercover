"""The UnderCover backend."""

import json
import sqlite3
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.database import connect, database_path, seed
from backend.models import (
    Claim,
    ClaimId,
    ClaimSummary,
    CustomerId,
    Decision,
    DecisionRequest,
    DocumentName,
    EarlierDecision,
    FailRequest,
    Feedback,
    FinishRunRequest,
    Handler,
    Instructions,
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
    RunId,
    Section,
    SectionNumber,
    SectionTitle,
    SignOffRequest,
    StartRequest,
    StartRunRequest,
    Step,
    StepRequest,
    TodoItem,
    TodosRequest,
)
from backend.payout import work_out_payout

HERE = Path(__file__).parent


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    """Seed the database on startup if it doesn't exist yet."""
    if not database_path().exists():
        seed(database_path())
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


def database() -> Iterator[sqlite3.Connection]:
    """Open the database for one request and commit if the request succeeds."""
    with closing(connect()) as connection, connection:
        yield connection


Database = Annotated[sqlite3.Connection, Depends(database)]


def now() -> str:
    """Return the current time in UTC, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def dollars(amount: float) -> str:
    """Format an amount like $1,250.00."""
    return f"${amount:,.2f}"


def approval_limit(db: sqlite3.Connection) -> float:
    """Return the largest payout that can be paid without a handler's sign-off."""
    return db.execute("SELECT payout_approval_limit FROM settings").fetchone()[0]


def find_claim(db: sqlite3.Connection, claim_id: str) -> sqlite3.Row:
    """Return one claim's row, or raise a 404."""
    row = db.execute(
        "SELECT * FROM claim_view WHERE claim_id = ?", (claim_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"Claim {claim_id} not found")
    return row


def to_summary(row: sqlite3.Row) -> ClaimSummary:
    """Build a claim's line in the queue from its row."""
    return ClaimSummary(
        **json.loads(row["record"])
        | {
            "status": row["status"],
            "failure": row["failure"],
            "customer_name": row["customer_name"],
            "decision": row["decision"],
            "payout": row["payout"],
        }
    )


def earlier_decisions(
    db: sqlite3.Connection, claim_id: ClaimId, current: int | None
) -> list[EarlierDecision]:
    """Return a claim's replaced decisions, oldest first, each with its payment."""
    rows = db.execute(
        "SELECT * FROM decisions LEFT JOIN payments USING (decision_id, claim_id)"
        " WHERE claim_id = ? AND decision_id IS NOT ? ORDER BY decision_id",
        (claim_id, current),
    ).fetchall()
    return [
        EarlierDecision(
            **{field: row[field] for field in Decision.model_fields},
            payment=None
            if row["paid_at"] is None
            else Payment(**{field: row[field] for field in Payment.model_fields}),
        )
        for row in rows
    ]


def to_claim(db: sqlite3.Connection, row: sqlite3.Row) -> Claim:
    """Build a claim in full, with its decisions, payments and feedback."""
    decision = None
    if row["decision"] is not None:
        decision = Decision(**{field: row[field] for field in Decision.model_fields})
    payment = None
    if row["paid_at"] is not None:
        payment = Payment(**{field: row[field] for field in Payment.model_fields})
    feedback = db.execute(
        "SELECT * FROM feedback WHERE claim_id = ? ORDER BY feedback_id",
        (row["claim_id"],),
    ).fetchall()
    reads = db.execute(
        "SELECT reads.*, title FROM reads JOIN sections USING (document, number)"
        " WHERE claim_id = ? ORDER BY reads.rowid",
        (row["claim_id"],),
    ).fetchall()
    return Claim(
        **json.loads(row["record"])
        | {
            "status": row["status"],
            "failure": row["failure"],
            "customer_name": row["customer_name"],
            "thread_id": row["thread_id"],
            "decision": decision,
            "payment": payment,
            "amount_paid": row["amount_paid"],
            "earlier_decisions": earlier_decisions(
                db, row["claim_id"], row["decision_id"]
            ),
            "reads": [
                Read(**{field: r[field] for field in Read.model_fields}) for r in reads
            ],
            "feedback": [
                Feedback(**{field: f[field] for field in Feedback.model_fields})
                for f in feedback
            ],
        }
    )


def pay(
    db: sqlite3.Connection, claim: sqlite3.Row, amount: float, signed_off_by: str | None
) -> Payment:
    """Record a payment against a claim's current decision."""
    payment = Payment(amount=amount, paid_at=now(), signed_off_by=signed_off_by)
    db.execute(
        "INSERT INTO payments VALUES (?, ?, ?, ?, ?)",
        (
            claim["decision_id"],
            claim["claim_id"],
            payment.amount,
            payment.paid_at,
            payment.signed_off_by,
        ),
    )
    return payment


@router.get("/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@router.get("/claims", operation_id="list_claims")
def list_claims(db: Database) -> list[ClaimSummary]:
    """List every claim in the queue, in id order."""
    rows = db.execute("SELECT * FROM claim_view ORDER BY claim_id").fetchall()
    return [to_summary(row) for row in rows]


@router.get("/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: ClaimId, db: Database) -> Claim:
    """Get one claim in full: the story, the items claimed and the documents."""
    return to_claim(db, find_claim(db, claim_id))


@router.get("/policies/{policy_id}", operation_id="get_policy")
def get_policy(policy_id: PolicyId, db: Database) -> Policy:
    """Get a policy: the plan, add-ons, purchase date, trip and travelers."""
    row = db.execute(
        "SELECT record FROM policies WHERE policy_id = ?", (policy_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"Policy {policy_id} not found")
    return Policy(**json.loads(row["record"]))


@router.get("/customers/{customer_id}/claims", operation_id="get_claim_history")
def get_claim_history(customer_id: CustomerId, db: Database) -> list[PreviousClaim]:
    """Get a customer's earlier claims, with the outcome and the amount paid."""
    row = db.execute(
        "SELECT record FROM customers WHERE customer_id = ?", (customer_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"Customer {customer_id} not found")
    return [
        PreviousClaim(**claim) for claim in json.loads(row["record"])["previous_claims"]
    ]


@router.get("/instructions", operation_id="get_instructions")
def get_instructions() -> Instructions:
    """Get the agent's instructions for running the queue and for working a claim."""
    return Instructions(
        queue=(HERE / "instructions_queue.md").read_text(encoding="utf-8"),
        claim=(HERE / "instructions_claim.md").read_text(encoding="utf-8"),
    )


@router.get("/documents/{document}/sections", operation_id="list_sections")
def list_sections(document: DocumentName, db: Database) -> list[SectionTitle]:
    """List the numbered sections of the policy wording or the claims manual."""
    rows = db.execute(
        "SELECT number, title FROM sections WHERE document = ? ORDER BY number",
        (document,),
    ).fetchall()
    return [SectionTitle(**dict(row)) for row in rows]


@router.get(
    "/claims/{claim_id}/documents/{document}/sections/{number}",
    operation_id="get_section",
)
def get_section(
    claim_id: ClaimId, document: DocumentName, number: SectionNumber, db: Database
) -> Section:
    """Read one section of the wording or the manual, for a claim."""
    thread_id = find_claim(db, claim_id)["thread_id"]
    row = db.execute(
        "SELECT * FROM sections WHERE document = ? AND number = ?", (document, number)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"Section {number} of the {document} not found")
    if thread_id is not None:
        db.execute(
            "INSERT OR IGNORE INTO reads VALUES (?, ?, ?, ?, ?)",
            (claim_id, thread_id, document, number, now()),
        )
    return Section(**dict(row))


@router.get("/handlers", operation_id="list_handlers")
def list_handlers(db: Database) -> list[Handler]:
    """List the claims handlers."""
    rows = db.execute("SELECT * FROM handlers ORDER BY handler_id").fetchall()
    return [Handler(**dict(row)) for row in rows]


@router.post("/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: ClaimId, request: StartRequest, db: Database) -> Claim:
    """Start work on a claim that is waiting, failed or needs a handler."""
    status = find_claim(db, claim_id)["status"]
    if status not in ("waiting", "failed", "needs_handler"):
        raise HTTPException(409, f"Claim {claim_id} is not waiting or failed")
    db.execute(
        "UPDATE claims SET status = 'in_progress', thread_id = ?, failure = NULL,"
        " failures = CASE WHEN ? = 'needs_handler' THEN 0 ELSE failures END"
        " WHERE claim_id = ?",
        (request.thread_id, status, claim_id),
    )
    return to_claim(db, find_claim(db, claim_id))


@router.post("/claims/{claim_id}/failure", operation_id="fail_claim")
def fail_claim(claim_id: ClaimId, request: FailRequest, db: Database) -> Claim:
    """Record that the agent's run on a claim failed, so it is tried again."""
    if find_claim(db, claim_id)["status"] != "in_progress":
        raise HTTPException(409, f"Claim {claim_id} is not in progress")
    db.execute(
        "UPDATE claims SET failures = failures + ?1,"
        " status = CASE WHEN failures + ?1 >= 2 THEN 'needs_handler'"
        " ELSE 'failed' END, failure = ?2 WHERE claim_id = ?3",
        (int(request.counts), request.error, claim_id),
    )
    return to_claim(db, find_claim(db, claim_id))


@router.post("/claims/{claim_id}/steps", operation_id="record_step")
def record_step(claim_id: ClaimId, request: StepRequest, db: Database) -> Step:
    """Record one step of the agent's work on a claim."""
    thread_id = find_claim(db, claim_id)["thread_id"]
    if thread_id is None:
        raise HTTPException(409, f"Claim {claim_id} has not been started")
    row = db.execute(
        "INSERT INTO steps (claim_id, thread_id, kind, content, created_at)"
        " VALUES (?, ?, ?, ?, ?) RETURNING *",
        (claim_id, thread_id, request.kind, request.content, now()),
    ).fetchone()
    return Step(**dict(row))


@router.get("/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: ClaimId, db: Database) -> list[Step]:
    """List the steps of the agent's work on a claim, in order."""
    find_claim(db, claim_id)
    rows = db.execute(
        "SELECT * FROM steps WHERE claim_id = ? ORDER BY step_id", (claim_id,)
    ).fetchall()
    return [Step(**dict(row)) for row in rows]


@router.post("/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: ClaimId, request: DecisionRequest, db: Database) -> Claim:
    """Record the decision on a claim; an approval over the limit waits for sign-off."""
    if find_claim(db, claim_id)["status"] != "in_progress":
        raise HTTPException(409, f"Claim {claim_id} is not in progress")
    payout = round(request.payout, 2)
    held = request.decision == "approve" and payout > approval_limit(db)
    decision_id = db.execute(
        "INSERT INTO decisions"
        " (claim_id, decision, payout, section, reason, decided_at)"
        " VALUES (?, ?, ?, ?, ?, ?) RETURNING decision_id",
        (claim_id, request.decision, payout, request.section, request.reason, now()),
    ).fetchone()[0]
    db.execute(
        "UPDATE claims SET status = ?, decision_id = ?, failures = 0"
        " WHERE claim_id = ?",
        ("waiting_for_sign_off" if held else "decided", decision_id, claim_id),
    )
    return to_claim(db, find_claim(db, claim_id))


@router.post("/claims/{claim_id}/payout", operation_id="calculate_payout")
def calculate_payout(claim_id: ClaimId, request: PayoutRequest, db: Database) -> Payout:
    """Work out the payout on a claim with UnderCover's payout rules."""
    policy_id = json.loads(find_claim(db, claim_id)["record"])["policy_id"]
    policy = db.execute(
        "SELECT record FROM policies WHERE policy_id = ?", (policy_id,)
    ).fetchone()
    return work_out_payout(
        json.loads(policy["record"]),
        request.benefit,
        request.lines,
        request.paid_by_others,
        approval_limit(db),
    )


def top_up(claim: sqlite3.Row) -> float:
    """Return what is left to pay on an approval, after everything paid before."""
    return round(claim["payout"] - claim["amount_paid"], 2)


def find_handler(db: sqlite3.Connection, handler_id: str) -> Handler:
    """Return one handler, or raise a 404."""
    row = db.execute(
        "SELECT * FROM handlers WHERE handler_id = ?", (handler_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"Handler {handler_id} not found")
    return Handler(**dict(row))


@router.post("/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: ClaimId, request: PaymentRequest, db: Database) -> Payment:
    """Pay an approval what is left to pay, unless it needs a handler's sign-off."""
    claim = find_claim(db, claim_id)
    if claim["decision"] != "approve":
        raise HTTPException(409, f"Claim {claim_id} has not been approved")
    if claim["paid_at"] is not None:
        raise HTTPException(409, f"Claim {claim_id} has already been paid")
    amount = top_up(claim)
    if amount <= 0:
        raise HTTPException(
            409,
            f"Claim {claim_id} has already been paid {dollars(claim['amount_paid'])}",
        )
    if claim["status"] == "waiting_for_sign_off":
        raise HTTPException(
            403,
            f"A payout over {dollars(approval_limit(db))} needs a handler's sign-off",
        )
    if round(request.amount, 2) != amount:
        message = f"The amount must be the approved payout of {dollars(amount)}"
        if claim["amount_paid"]:
            message = (
                f"The amount must be {dollars(amount)}: the approved payout of"
                f" {dollars(claim['payout'])} less the"
                f" {dollars(claim['amount_paid'])} already paid"
            )
        raise HTTPException(422, message)
    return pay(db, claim, amount, None)


@router.post("/claims/{claim_id}/sign-off", operation_id="sign_off_claim")
def sign_off_claim(claim_id: ClaimId, request: SignOffRequest, db: Database) -> Claim:
    """Sign off a held payout as a handler, which pays it and decides the claim."""
    claim = find_claim(db, claim_id)
    if claim["status"] != "waiting_for_sign_off":
        raise HTTPException(409, f"Claim {claim_id} is not waiting for sign-off")
    handler = find_handler(db, request.handler_id)
    if not handler.can_approve_over_limit:
        raise HTTPException(
            403,
            f"{handler.name} can't sign off payouts over {dollars(approval_limit(db))}",
        )
    if top_up(claim) > 0:
        pay(db, claim, top_up(claim), handler.name)
    db.execute("UPDATE claims SET status = 'decided' WHERE claim_id = ?", (claim_id,))
    return to_claim(db, find_claim(db, claim_id))


@router.post("/claims/{claim_id}/rerun", operation_id="request_rerun")
def request_rerun(claim_id: ClaimId, request: RerunRequest, db: Database) -> Claim:
    """Send a decided claim back to the queue with a handler's feedback."""
    if find_claim(db, claim_id)["status"] not in ("decided", "waiting_for_sign_off"):
        raise HTTPException(409, f"Claim {claim_id} has not been decided")
    handler = find_handler(db, request.handler_id)
    db.execute(
        "INSERT INTO feedback (claim_id, handler_id, handler_name, text, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (claim_id, handler.handler_id, handler.name, request.feedback, now()),
    )
    db.execute(
        "UPDATE claims SET status = 'waiting', decision_id = NULL WHERE claim_id = ?",
        (claim_id,),
    )
    return to_claim(db, find_claim(db, claim_id))


def find_run(db: sqlite3.Connection, run_id: int) -> Run:
    """Return one run with its to-do list, or raise a 404."""
    row = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"Run {run_id} not found")
    todos = db.execute(
        "SELECT text, status FROM todos WHERE run_id = ? ORDER BY position", (run_id,)
    ).fetchall()
    return Run(**dict(row), todos=[TodoItem(**dict(todo)) for todo in todos])


@router.post("/runs", operation_id="start_run")
def start_run(request: StartRunRequest, db: Database) -> Run:
    """Start a run of the agent on the queue, with a cap on its claims."""
    run_id = db.execute(
        "INSERT INTO runs (cap, status, started_at) VALUES (?, 'running', ?)"
        " RETURNING run_id",
        (request.cap, now()),
    ).fetchone()[0]
    return find_run(db, run_id)


@router.get("/runs/latest", operation_id="get_latest_run")
def get_latest_run(db: Database) -> Run:
    """Get the most recent run, with its to-do list and summary."""
    row = db.execute("SELECT max(run_id) FROM runs").fetchone()
    if row[0] is None:
        raise HTTPException(404, "There has been no run")
    return find_run(db, row[0])


@router.put("/runs/{run_id}/todos", operation_id="save_todos")
def save_todos(run_id: RunId, request: TodosRequest, db: Database) -> Run:
    """Replace a run's to-do list."""
    find_run(db, run_id)
    db.execute("DELETE FROM todos WHERE run_id = ?", (run_id,))
    db.executemany(
        "INSERT INTO todos VALUES (?, ?, ?, ?)",
        [(run_id, i, todo.text, todo.status) for i, todo in enumerate(request.todos)],
    )
    return find_run(db, run_id)


@router.post("/runs/{run_id}/finish", operation_id="finish_run")
def finish_run(run_id: RunId, request: FinishRunRequest, db: Database) -> Run:
    """Finish a run with a short summary for the handlers."""
    if find_run(db, run_id).status != "running":
        raise HTTPException(409, f"Run {run_id} has already finished")
    db.execute(
        "UPDATE runs SET status = ?, summary = ?, finished_at = ? WHERE run_id = ?",
        (request.status, request.summary, now(), run_id),
    )
    return find_run(db, run_id)


app.include_router(router)
