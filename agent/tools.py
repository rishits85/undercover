"""Every tool the agents use, and the context each agent's tools share.

The claim agent's tools act on the one claim in its ClaimContext, so it can't
decide any other. It has no tool to pay, and none to start a run: the claim graph
pays an approval, and the dispatcher runs the queue. A tool that the backend
refuses raises api.BackendError, which the graph turns into a reply the model can
read.

The improver's four tools, named as in labs/week2day5.ipynb since its recipe names
them, act on the one round in its ImproverContext and reach the backend through
agent/improver_api.py. The two propose tools run only once a handler approves
them: HumanInTheLoopMiddleware pauses the improver before they run.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from langchain.tools import ToolRuntime
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from agent import api, improver_api

Document = Literal["wording", "manual"]


@dataclass(frozen=True)
class ClaimContext:
    claim_id: str
    run_id: int = 0
    """The dispatch or evaluation working the claim, or 0 for none."""
    agent: int = 0
    """Which of the run's claim agents is working it, or 0 for none."""
    run_tag: str = ""
    """The run's tag in Langfuse, such as dispatch-4, or "" for none."""


def as_text(data: Any) -> str:
    return json.dumps(data)


# The claim agent's tools


@tool
def get_claim(runtime: ToolRuntime[ClaimContext]) -> str:
    """Get your claim in full: the story, the items claimed and the documents."""
    return as_text(api.get_claim(runtime.context.claim_id))


@tool
def get_policy(policy_id: str) -> str:
    """Get a policy: the plan, add-ons, purchase date, trip and travelers."""
    return as_text(api.get_policy(policy_id))


@tool
def get_claim_history(customer_id: str) -> str:
    """Get a customer's earlier claims, with the outcome and the amount paid."""
    return as_text(api.get_claim_history(customer_id))


@tool
def list_sections(document: Document) -> str:
    """List the numbered sections of the policy wording or the claims manual."""
    return as_text(api.list_sections(document))


@tool
def get_section(
    document: Document, number: int, runtime: ToolRuntime[ClaimContext]
) -> str:
    """Read one numbered section of the policy wording or the claims manual."""
    return as_text(api.get_section(runtime.context.claim_id, document, number))


Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]


class Line(BaseModel):
    """One covered item or expense on a claim."""

    description: str = Field(description="What the item or expense is")
    amount: float = Field(
        description="The total claimed for the line in US dollars, before any limits."
        " For several items, the total for all of them"
    )
    quantity: int = Field(
        default=1,
        ge=1,
        description="How many separate items the line holds, such as 3 for three"
        " shirts. A pair or a set is one item",
    )
    kind: Literal[
        "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
    ] = Field(
        description=(
            "item: a belonging, or a pair or set that counts as one item. "
            "electronics: only a phone, tablet, laptop, camera or its lens, e-reader"
            " or smartwatch; any other device is an item. "
            "cash: cash that was lost or stolen. "
            "expense: any other cost with a receipt, such as a medical bill, a meal,"
            " a taxi, a fee or a prepaid trip cost. "
            "hotel: a hotel during a trip delay. "
            "meals_without_receipts: meals during a trip delay with no receipts."
        )
    )
    nights: int = Field(default=0, description="For a hotel, the number of nights")
    hours: float = Field(
        default=0, description="For meals without receipts, the delay in hours"
    )


@tool(parse_docstring=True)
def calculate_payout(
    benefit: Benefit,
    lines: list[Line],
    paid_by_others: float,
    runtime: ToolRuntime[ClaimContext],
) -> str:
    """Work out the payout on your approved claim with UnderCover's payout rules.

    Args:
        benefit: The benefit the claim is paid under
        lines: The covered items and expenses, one for each line of the claim, with
            any excluded ones left out. A pair or a set counts as one item
        paid_by_others: Anything a carrier, hotel or other party has paid or
            refunded for the same loss, or 0
    """
    return as_text(
        api.calculate_payout(
            runtime.context.claim_id,
            benefit,
            [line.model_dump() for line in lines],
            paid_by_others,
        )
    )


@tool
def record_decision(
    decision: Literal["approve", "decline", "refer"],
    payout: float,
    section: str,
    reason: str,
    runtime: ToolRuntime[ClaimContext],
) -> str:
    """Record your decision; an approval over the limit waits for sign-off."""
    claim_id = runtime.context.claim_id
    return as_text(api.record_decision(claim_id, decision, payout, section, reason))


CLAIM_TOOLS = [
    get_claim,
    get_policy,
    get_claim_history,
    list_sections,
    get_section,
    calculate_payout,
    record_decision,
]


# The improver's tools


@dataclass(frozen=True)
class ImproverContext:
    round_id: int
    run_trial: Callable[[int], str]
    """Runs the round's new version on both sets and asks for the verdict. The
    improver gives it here, since the tools can't reach the dispatcher themselves."""


def approved(round_id: int, kind: str) -> dict[str, Any]:
    """The round's latest approved proposal of a kind."""
    found = [
        p
        for p in improver_api.get_round(round_id)["proposals"]
        if p["kind"] == kind and p["status"] == "approved"
    ]
    return found[-1]


@tool
def read_results(runtime: ToolRuntime[ImproverContext]) -> str:
    """Read the current version of the claim agent's configuration, its scores, its
    mistakes and weakest explanations on the evaluation set, the earlier rounds, the
    objectives, the noise and tolerance, the spending left and the models allowed."""
    return as_text(improver_api.get_round_view(runtime.context.round_id))


@tool(parse_docstring=True)
def propose_change(
    instructions: str,
    model: str,
    reasoning_effort: str,
    reason: str,
    runtime: ToolRuntime[ImproverContext],
) -> str:
    """Propose a new version of the claim agent's configuration. A handler reviews it
    before it's saved.

    Args:
        instructions: The claim agent's complete instructions
        model: One of the models allowed
        reasoning_effort: A reasoning effort allowed for that model
        reason: Why this change should improve the scores
    """
    round_id = runtime.context.round_id
    proposal = approved(round_id, "change")
    version = improver_api.create_version(round_id, proposal["proposal_id"])
    return f"Saved as version {version['version_tried']}. Run the evaluation next."


@tool
def run_evaluation(runtime: ToolRuntime[ImproverContext]) -> str:
    """Run the newest version once on the evaluation set and twice on the held-out
    set, then keep it or roll it back."""
    return runtime.context.run_trial(runtime.context.round_id)


@tool(parse_docstring=True)
def propose_recipe(
    recipe: str, reason: str, runtime: ToolRuntime[ImproverContext]
) -> str:
    """Propose a new version of your recipe for improving the claim agent. A handler
    reviews it before it's saved.

    Args:
        recipe: The complete new recipe
        reason: What this round showed, and why the new recipe should lead to better
            changes
    """
    round_id = runtime.context.round_id
    proposal = approved(round_id, "recipe")
    improver_api.create_recipe(round_id, proposal["proposal_id"])
    return "Saved as the new recipe. The round is done."


IMPROVER_TOOLS = [read_results, propose_change, run_evaluation, propose_recipe]
APPROVED_BY_A_HANDLER = ("propose_change", "propose_recipe")
