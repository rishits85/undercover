"""The shapes of the backend's requests and responses."""

from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

Status = Literal[
    "waiting",
    "in_progress",
    "waiting_for_sign_off",
    "decided",
    "failed",
    "needs_handler",
]
TodoStatus = Literal["to_do", "in_progress", "done", "left_for_handler"]
RunStatus = Literal["running", "finished", "stopped"]
DecisionKind = Literal["approve", "decline", "refer"]
DocumentName = Literal["wording", "manual"]
StepKind = Literal["tool_call", "tool_result", "message"]


class Item(BaseModel):
    description: str
    category: str
    amount: float


class Document(BaseModel):
    name: str
    type: str
    content: str


class Decision(BaseModel):
    decision: DecisionKind
    payout: float
    section: str
    reason: str
    decided_at: str


class Payment(BaseModel):
    amount: float
    paid_at: str
    signed_off_by: str | None


class EarlierDecision(Decision):
    payment: Payment | None


class Feedback(BaseModel):
    handler_id: str
    handler_name: str
    text: str
    created_at: str


class ClaimSummary(BaseModel):
    claim_id: str
    customer_name: str
    claim_type: str
    summary: str
    amount_claimed: float
    submitted_on: str
    status: Status
    decision: DecisionKind | None
    payout: float | None
    failure: str | None


class SectionTitle(BaseModel):
    number: int
    title: str


class Section(SectionTitle):
    document: DocumentName
    text: str


class Read(BaseModel):
    thread_id: str
    document: DocumentName
    number: int
    title: str
    read_at: str


class Claim(BaseModel):
    claim_id: str
    policy_id: str
    customer_id: str
    customer_name: str
    claim_type: str
    submitted_on: str
    incident_date: str
    incident_location: str
    summary: str
    story: str
    items: list[Item]
    amount_claimed: float
    documents: list[Document]
    status: Status
    failure: str | None
    thread_id: str | None
    decision: Decision | None
    payment: Payment | None
    amount_paid: float
    earlier_decisions: list[EarlierDecision]
    feedback: list[Feedback]
    reads: list[Read]


class Trip(BaseModel):
    destination: str
    departs_on: str
    returns_on: str
    trip_cost: float


class Policy(BaseModel):
    policy_id: str
    customer_id: str
    plan: str
    add_ons: list[str]
    purchased_on: str
    sold_through: str
    trip: Trip
    travelers: list[str]
    status: str


class PreviousClaim(BaseModel):
    claim_id: str
    filed_on: str
    incident_date: str
    claim_type: str
    summary: str
    outcome: str
    amount_paid: float


class Handler(BaseModel):
    handler_id: str
    name: str
    role: str
    can_approve_over_limit: bool


class Step(BaseModel):
    step_id: int
    thread_id: str
    kind: StepKind
    content: str
    created_at: str


class Instructions(BaseModel):
    queue: str
    claim: str


class StartRequest(BaseModel):
    thread_id: str = Field(min_length=1)


class StepRequest(BaseModel):
    kind: StepKind
    content: str = Field(min_length=1)


class DecisionRequest(BaseModel):
    decision: DecisionKind
    payout: float = Field(
        ge=0, description="In US dollars, 0 for a decline or referral"
    )
    section: str = Field(
        min_length=1, description="The section of the policy wording relied on"
    )
    reason: str = Field(
        min_length=1, description="Two or three sentences explaining the decision"
    )

    @model_validator(mode="after")
    def check_payout(self) -> Self:
        """An approval pays something, and a decline or referral pays nothing."""
        if self.decision == "approve" and self.payout == 0:
            raise ValueError("An approval needs a payout above zero")
        if self.decision != "approve" and self.payout != 0:
            raise ValueError("A decline or a referral has a payout of zero")
        return self


class PaymentRequest(BaseModel):
    amount: float = Field(gt=0, description="The approved payout in US dollars")


class SignOffRequest(BaseModel):
    handler_id: str


class RerunRequest(BaseModel):
    handler_id: str
    feedback: str = Field(
        min_length=1,
        description="What the agent should know when it works the claim again",
    )


class FailRequest(BaseModel):
    error: str = Field(min_length=1, description="Why the agent's run failed")
    counts: bool = Field(
        description="False when the agent tries again at once, as after rate limiting"
    )


class TodoItem(BaseModel):
    text: str = Field(min_length=1)
    status: TodoStatus


class Run(BaseModel):
    run_id: int
    cap: int
    status: RunStatus
    started_at: str
    finished_at: str | None
    summary: str | None
    todos: list[TodoItem]


class StartRunRequest(BaseModel):
    cap: int = Field(ge=0, description="The most claims the run may work, 0 for no cap")


class TodosRequest(BaseModel):
    todos: list[TodoItem]


class FinishRunRequest(BaseModel):
    status: Literal["finished", "stopped"]
    summary: str = Field(min_length=1, description="A short note for the handlers")
