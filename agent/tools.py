"""Every tool the agents use, and the context each agent's tools share.

The claim agent's tools act on the one claim in its ClaimContext, so it can't
decide or pay any other. The orchestrator's tools share the run's RunContext.
A tool that the backend refuses raises api.BackendError, which the harness
turns into a reply the model can read.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain.tools import ToolRuntime
from langchain_core.tools import tool
from pydantic import BaseModel

from agent import api, claims

Document = Literal["wording", "manual"]


@dataclass(frozen=True)
class ClaimContext:
    claim_id: str


@dataclass
class RunContext:
    run_id: int
    cap: int
    hand_off: Callable[[str], str]
    """Works one claim with a new claim agent and returns its line."""
    started: list[str] = field(default_factory=list)
    summary: str | None = None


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


@tool
def pay_claim(amount: float, runtime: ToolRuntime[ClaimContext]) -> str:
    """Pay your approved claim its payout, unless it needs a handler's sign-off."""
    return as_text(api.pay_claim(runtime.context.claim_id, amount))


CLAIM_TOOLS = [
    get_claim,
    get_policy,
    get_claim_history,
    list_sections,
    get_section,
    record_decision,
    pay_claim,
]


# The orchestrator's tools


class Todo(BaseModel):
    text: str
    status: Literal["to_do", "in_progress", "done", "left_for_handler"]


@tool
def list_waiting_claims() -> str:
    """List the claims the run may work: waiting ones and failed ones to retry."""
    keep = ("claim_id", "claim_type", "summary", "amount_claimed", "submitted_on")
    return as_text(
        [
            {key: c[key] for key in (*keep, "status", "failure")}
            for c in claims.claims_in_queue()
        ]
    )


@tool
def write_todos(todos: list[Todo], runtime: ToolRuntime[RunContext]) -> str:
    """Replace the run's to-do list, which the handlers watch on the dashboard."""
    api.save_todos(runtime.context.run_id, [todo.model_dump() for todo in todos])
    return f"Saved {len(todos)} items"


@tool
def work_claim(claim_id: str, runtime: ToolRuntime[RunContext]) -> str:
    """Hand one claim to a new claim agent, which decides it and reports a line."""
    run = runtime.context
    status = api.get_claim(claim_id)["status"]
    if status not in claims.IN_QUEUE:
        return f"{claim_id} can't be worked: its state is {status}"
    if claim_id not in run.started:
        if run.cap and len(run.started) >= run.cap:
            return f"The cap of {run.cap} claims is reached: {claim_id} stays waiting"
        run.started.append(claim_id)
    return run.hand_off(claim_id)


@tool
def finish_run(summary: str, runtime: ToolRuntime[RunContext]) -> str:
    """Finish the run with a short summary for the handlers."""
    run = runtime.context
    if reason := claims.unfinished(run.started, run.cap):
        return reason
    api.finish_run(run.run_id, "finished", summary)
    run.summary = summary
    return "Run finished"


QUEUE_TOOLS = [list_waiting_claims, write_todos, work_claim, finish_run]
