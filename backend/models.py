"""The shapes of the backend's requests and responses."""

from typing import Annotated, Literal, Self

from fastapi import Path
from pydantic import BaseModel, ConfigDict, Field, model_validator

Status = Literal[
    "waiting",
    "in_progress",
    "waiting_for_sign_off",
    "decided",
    "failed",
    "needs_handler",
]
RunStatus = Literal["running", "finished", "stopped"]
RunKind = Literal["dispatch", "evaluation"]
LabelledSet = Literal["evaluation", "held_out"]
DecisionKind = Literal["approve", "decline", "refer"]
DocumentName = Literal["wording", "manual"]
StepKind = Literal["tool_call", "tool_result", "message"]

ClaimId = Annotated[str, Path(pattern=r"^CLM-\d+$")]
PolicyId = Annotated[str, Path(pattern=r"^POL-\d+$")]
CustomerId = Annotated[str, Path(pattern=r"^CUS-\d+$")]
RunId = Annotated[int, Path(ge=1)]
WorkId = Annotated[int, Path(ge=1)]
SectionNumber = Annotated[int, Path(ge=0)]
Dollars = Annotated[float, Field(allow_inf_nan=False)]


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
    signed_off_by: str | None
    signed_off_at: str | None


class Payment(BaseModel):
    amount: float
    paid_at: str
    signed_off_by: str | None
    signed_off_at: str | None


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
    sent_back: bool = Field(
        description="Sent back by a handler, and the agent hasn't started on it"
    )
    worked_by: str | None = Field(
        description="The dispatch and claim agent that last worked it"
    )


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
    sent_back: bool
    evaluation_id: int | None = Field(description="The evaluation it is a copy in")
    copy_of: str | None = Field(description="The claim it is a copy of")
    thread_id: str | None
    decision: Decision | None
    payment: Payment | None
    amount_paid: float
    earlier_decisions: list[EarlierDecision]
    feedback: list[Feedback]
    reads: list[Read]
    cost: float = Field(description="What the agent's model calls on it have cost")
    seconds: float = Field(description="How long the agent has spent working it")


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
    email: str
    can_approve_over_limit: bool


class SignedInHandler(BaseModel):
    handler: Handler
    approval_limit: float


class Step(BaseModel):
    step_id: int
    thread_id: str
    kind: StepKind
    content: str
    created_at: str


class RequestBody(BaseModel):
    """A request body: every field is bounded and unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")


class StartRequest(RequestBody):
    thread_id: str = Field(min_length=1, max_length=100)


class StepRequest(RequestBody):
    kind: StepKind
    content: str = Field(min_length=1, max_length=200_000)


class DecisionRequest(RequestBody):
    decision: DecisionKind
    payout: Dollars = Field(
        ge=0, description="In US dollars, 0 for a decline or referral"
    )
    section: str = Field(
        min_length=1,
        max_length=200,
        description="The section of the policy wording relied on",
    )
    reason: str = Field(
        min_length=1,
        max_length=4000,
        description="Two or three sentences explaining the decision",
    )

    @model_validator(mode="after")
    def check_payout(self) -> Self:
        """An approval pays something, and a decline or referral pays nothing."""
        if self.decision == "approve" and self.payout == 0:
            raise ValueError("An approval needs a payout above zero")
        if self.decision != "approve" and self.payout != 0:
            raise ValueError("A decline or a referral has a payout of zero")
        return self


class PaymentRequest(RequestBody):
    amount: Dollars = Field(gt=0, description="The approved payout in US dollars")


class RerunRequest(RequestBody):
    feedback: str = Field(
        min_length=1,
        max_length=4000,
        description="What the agent should know when it works the claim again",
    )


Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]
LineKind = Literal[
    "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
]


class PayoutLine(RequestBody):
    """One covered item or expense on a claim."""

    description: str = Field(min_length=1, max_length=500)
    amount: Dollars = Field(ge=0, description="The total claimed for the line")
    quantity: int = Field(ge=1, le=1000, description="How many separate items")
    kind: LineKind
    nights: int = Field(ge=0, le=365, description="For a hotel, the nights")
    hours: float = Field(
        ge=0, le=8760, allow_inf_nan=False, description="For meals, the delay"
    )


class PayoutRequest(RequestBody):
    benefit: Benefit
    lines: list[PayoutLine] = Field(min_length=1, max_length=100)
    paid_by_others: Dollars = Field(
        ge=0, description="What others have paid or refunded for the same loss"
    )


class PayoutStep(BaseModel):
    step: str
    amount: float


class Payout(BaseModel):
    calculation: list[PayoutStep]
    payout: float
    needs_sign_off: bool


class FailRequest(RequestBody):
    error: str = Field(
        min_length=1, max_length=2000, description="Why the agent's run failed"
    )
    counts: bool = Field(
        description="False when the agent tries again at once, as after rate limiting"
    )


class RunClaim(BaseModel):
    claim_id: str
    summary: str
    status: Status
    decision: DecisionKind | None
    payout: float | None
    agent: int | None = Field(description="The run's claim agent that last worked it")
    started_at: str | None = Field(description="When the run first started on it")
    seconds: float = Field(description="The agent's time on it in this run")
    cost: float = Field(description="Its model calls' cost in this run")


class Run(BaseModel):
    run_id: int
    kind: RunKind
    version: int
    round_id: int | None = Field(description="The improver's round it ran in")
    concurrency: int
    model: str
    reasoning_effort: str
    labelled_set: LabelledSet | None
    tiny: bool
    status: RunStatus
    started_at: str
    finished_at: str | None
    summary: str | None
    cost: float = Field(description="Every model call in the run, failed attempts too")
    seconds: float = Field(description="From the run's start to its end, or to now")
    claims: list[RunClaim]


Concurrency = Annotated[int, Field(ge=1, le=25, description="Claim agents at once")]


class CreateDispatchRequest(RequestBody):
    version: int = Field(ge=1, le=100_000, description="The configuration's version")
    concurrency: Concurrency
    model: str = Field(min_length=1, max_length=200)
    reasoning_effort: str = Field(min_length=1, max_length=20)


class DispatchRequest(RequestBody):
    concurrency: Concurrency


class EvaluationRequest(RequestBody):
    labelled_set: LabelledSet
    tiny: bool = Field(description="Just the set's five tiny claims")
    concurrency: Concurrency


class CreateEvaluationRequest(EvaluationRequest):
    version: int = Field(ge=1, le=100_000, description="The configuration's version")
    round_id: int = Field(ge=0, description="The improver's round, or 0 for none")
    model: str = Field(min_length=1, max_length=200)
    reasoning_effort: str = Field(min_length=1, max_length=20)


class Measures(BaseModel):
    grade: float | None = Field(description="The judge's average, 0 (F) to 3 (A)")
    decision_accuracy: float
    accuracy: float
    cost_of_mistakes: float
    straight_through: float
    cost_per_claim: float
    seconds_per_claim: float
    run_seconds: float


class EvaluationClaim(BaseModel):
    claim_id: str
    copy_of: str
    summary: str
    status: Status
    handler_decision: DecisionKind
    handler_payout: float
    agent_decision: DecisionKind = Field(description="Refer when it didn't decide")
    agent_payout: float
    reason: str | None
    right: bool
    mistake_cost: float
    cost: float
    seconds: float
    grade: float | None = Field(description="The judge's score, or none if ungraded")
    letter: str | None
    same_grounds: float | None = Field(description="Probability, 0 to 1")
    same_section: float | None = Field(description="Probability, 0 to 1")


class Evaluation(BaseModel):
    run: Run
    measures: Measures
    judge_cost: float = Field(description="What the judge cost, apart from the agent")
    claims: list[EvaluationClaim]


class RunClaimsRequest(RequestBody):
    claim_ids: list[Annotated[str, Field(pattern=r"^CLM-\d+$", max_length=20)]] = Field(
        max_length=500
    )


class FinishRunRequest(RequestBody):
    status: Literal["finished", "stopped"]


class ModelCallRequest(RequestBody):
    run_id: int = Field(ge=0, description="The run it happened in, or 0 for none")
    model: str = Field(min_length=1, max_length=200)
    input_tokens: int = Field(ge=0, le=10_000_000)
    output_tokens: int = Field(ge=0, le=10_000_000)
    cost: Dollars = Field(ge=0, description="What the call cost in US dollars")


class ModelCall(BaseModel):
    call_id: int
    run_id: int | None
    thread_id: str
    model: str
    input_tokens: int
    output_tokens: int
    cost: float
    created_at: str


class WorkRequest(RequestBody):
    run_id: int = Field(ge=0, description="The run it happened in, or 0 for none")
    agent: int = Field(
        ge=0, le=25, description="The run's claim agent working it, or 0 for none"
    )


class Work(BaseModel):
    work_id: int
    claim_id: str
    run_id: int | None
    thread_id: str
    agent: int
    started_at: str
    finished_at: str | None
    seconds: float | None


class Objectives(RequestBody):
    """Floors on the held-out set, below which no version is kept."""

    accuracy: float = Field(ge=0, le=1, description="Share of claims right")
    grade: float = Field(ge=0, le=3, description="The judge's average, 0 to 3")


class Margins(RequestBody):
    """How far each measure moves: accuracy and grade as differences, cost and
    time as fractions of the old value."""

    accuracy: float = Field(ge=0, le=1)
    grade: float = Field(ge=0, le=3)
    cost_per_claim: float = Field(ge=0, le=10)
    seconds_per_claim: float = Field(ge=0, le=10)


class SettingsValues(RequestBody):
    approval_limit: Dollars = Field(
        ge=1, le=1_000_000, description="Payouts over this need a sign-off"
    )
    objectives: Objectives
    noise: Margins = Field(description="How far a measure must improve to count")
    tolerance: Margins = Field(description="How far a measure may get worse")
    round_spending_limit: Dollars = Field(
        ge=0, le=100, description="What one round may spend, in US dollars"
    )
    improver_concurrency: Concurrency = Field(
        description="Claim agents at once in the improver's evaluations"
    )


class Settings(SettingsValues):
    settings_id: int
    changed_by: str
    changed_at: str


class AllowedModel(BaseModel):
    model: str
    reasoning_efforts: list[str]
    input_price: float = Field(description="US dollars per million input tokens")
    output_price: float = Field(description="US dollars per million output tokens")


VersionStatus = Literal["kept", "on_trial", "rolled_back", "stopped"]
VersionNumber = Annotated[int, Path(ge=1, le=100_000)]


class Configuration(BaseModel):
    """What the claim agent works from in one version: no scores."""

    version: int
    instructions: str
    model: str
    reasoning_effort: str


class ConfigurationVersion(Configuration):
    what_changed: str
    reason: str
    proposed_by: str
    approved_by: str
    approved_at: str
    round_id: int | None
    base_version: int | None = Field(description="The version it changed")
    status: VersionStatus
    current: bool
    scores: "VersionScores"
    diff: list["DiffLine"] = Field(description="From the version it changed")


RoundStage = Literal[
    "first_evaluations",
    "improving",
    "waiting_for_change",
    "evaluating",
    "verdict",
    "waiting_for_recipe",
    "finished",
    "stopped",
]
ProposalKind = Literal["change", "recipe"]
ProposalStatus = Literal["waiting", "approved", "rejected", "refused", "withdrawn"]
RoundId = Annotated[int, Path(ge=1)]
ProposalId = Annotated[int, Path(ge=1)]
Name = Annotated[str, Field(min_length=1, max_length=200)]
LongText = Annotated[str, Field(min_length=1, max_length=50_000)]


class Scores(BaseModel):
    """A version's scores on one set: the averages of its rounds' evaluations."""

    runs: int
    decision_accuracy: float
    accuracy: float
    grade: float | None
    cost_of_mistakes: float
    straight_through: float
    cost_per_claim: float
    seconds_per_claim: float


class VersionScores(BaseModel):
    evaluation: Scores | None
    held_out: Scores | None


class DiffLine(BaseModel):
    kind: Literal["added", "removed", "same", "gap"]
    text: str


class Proposal(BaseModel):
    proposal_id: int
    round_id: int
    kind: ProposalKind
    status: ProposalStatus
    reason: str
    instructions: str | None
    model: str | None
    reasoning_effort: str | None
    recipe: str | None
    model_before: str | None = Field(description="For a change: the model it replaces")
    effort_before: str | None
    diff: list[DiffLine] = Field(description="From the version or recipe before")
    proposed_at: str
    decided_by: str | None
    decided_at: str | None
    message: str | None = Field(description="A rejection's reason, or a refusal's")


class Round(BaseModel):
    round_id: int
    thread_id: str
    recipe_version: int
    settings: Settings
    base_version: int = Field(description="The current version when it started")
    stage: RoundStage
    progress: int = Field(description="Evaluations done in this stage, of 3")
    version_tried: int | None
    reason: str | None
    held_out_before: Scores | None
    held_out_after: Scores | None
    verdict: Literal["kept", "rolled_back"] | None
    why: str | None
    started_by: str
    started_at: str
    finished_at: str | None
    stopped_by: str | None
    cost: float = Field(description="The improver, its evaluations and the judge")
    spending_left: float
    evaluations_needed: dict[str, int] = Field(
        description="First evaluations the version it started from still needs"
    )
    evaluations: list[int]
    proposals: list[Proposal]


class RecipeVersion(BaseModel):
    version: int
    text: str
    reason: str
    approved_by: str
    approved_at: str
    round_id: int | None
    current: bool
    diff: list[DiffLine]


class StartRoundRequest(RequestBody):
    started_by: Name


class StageRequest(RequestBody):
    stage: Literal["first_evaluations", "improving", "evaluating", "verdict"]
    progress: int = Field(ge=0, le=3)


class ChangeProposal(RequestBody):
    instructions: LongText
    model: Name
    reasoning_effort: Annotated[str, Field(min_length=1, max_length=20)]
    reason: LongText


class RecipeProposal(RequestBody):
    recipe: LongText
    reason: LongText


class ProposalDecision(RequestBody):
    decision: Literal["approve", "reject"]
    message: str = Field(
        max_length=4000, description="Why, for a rejection; empty for an approval"
    )

    @model_validator(mode="after")
    def a_rejection_says_why(self) -> Self:
        if self.decision == "reject" and not self.message.strip():
            raise ValueError("A rejection needs a reason")
        return self


class RecordedDecision(ProposalDecision):
    handler: Name


class RoundFailure(RequestBody):
    error: str = Field(min_length=1, max_length=1000)


class FromProposal(RequestBody):
    proposal_id: int = Field(ge=1)


class ImproverCallRequest(RequestBody):
    model: Name
    input_tokens: int = Field(ge=0, le=10_000_000)
    output_tokens: int = Field(ge=0, le=10_000_000)
    cost: Dollars = Field(ge=0)


class BesideHandler(BaseModel):
    """One evaluation-set claim, the agent's answer beside the handler's."""

    claim_id: str
    summary: str
    agent: dict[str, str | float | None]
    handler: dict[str, str | float]
    judge: dict[str, str | float | None]


class RoundView(BaseModel):
    """What the improver reads: nothing from the held-out set but its scores."""

    current_version: Configuration
    scores: VersionScores
    wrong: list[BesideHandler]
    explained_least_well: list[BesideHandler]
    earlier_rounds: list[dict[str, object]]
    objectives_on_the_held_out_set: Objectives
    noise: Margins
    tolerance: Margins
    rule: str
    spending_left: float
    models_allowed: list[AllowedModel]


ConfigurationVersion.model_rebuild()
