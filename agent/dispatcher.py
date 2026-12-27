"""The dispatcher: works the queue with up to N claim agents at once, with no model.

A LangGraph graph in the style of labs/week2day4.ipynb. list_claims chooses the
claims by UnderCover's rules and fan_out sends each one to work_claim, which hands
it to harness.run_claim, the only place the dispatcher touches the claim agent.
max_concurrency caps how many claim agents work at once. Each claim keeps its own
thread and saves its own progress, so the dispatcher saves none: the next dispatch
finishes what a stopped one left.

A claim that hits a rate limit or a timeout waits and carries on from its last
step, as the same attempt. When the retries run out, the error handler leaves it
in progress for the next dispatch, so no error stops the dispatch.
"""

import operator
import queue
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import RetryPolicy, Send

from agent import api, claims, harness, provider

RETRY_POLICY = RetryPolicy(
    retry_on=(ModelRateLimitError, ModelTimeoutError),
    max_attempts=4,
    initial_interval=5.0,
    backoff_factor=2.0,
    max_interval=60.0,
)


TO_WORK = ("waiting", "failed", "in_progress")


class Dispatch(TypedDict):
    """What the dispatcher keeps for one run."""

    run_id: int
    kind: str
    round_id: int
    configuration: dict[str, Any]
    claims: list[str]
    results: Annotated[list[str], operator.add]


class ClaimTask(TypedDict):
    """One claim for a claim agent to work."""

    run_id: int
    kind: str
    round_id: int
    configuration: dict[str, Any]
    claim_id: str


@dataclass
class Agents:
    """The run's claim agents, numbered 1 to N. A worker takes a free number."""

    free: "queue.SimpleQueue[int]"

    @classmethod
    def numbered(cls, count: int) -> "Agents":
        free: queue.SimpleQueue[int] = queue.SimpleQueue()
        for number in range(1, count + 1):
            free.put(number)
        return cls(free)


def list_claims(state: Dispatch):
    """Choose the claims to work, and record a dispatch's with the run.

    A dispatch works the queue's claims. An evaluation works its own copies, which
    the backend made when it created the evaluation.
    """
    if state["kind"] == "evaluation":
        run = api.get_run(state["run_id"])
        return {
            "claims": [c["claim_id"] for c in run["claims"] if c["status"] in TO_WORK]
        }
    chosen = claims.claims_to_dispatch()
    api.add_run_claims(state["run_id"], chosen)
    return {"claims": chosen}


def fan_out(state: Dispatch):
    """Send each claim to a claim agent, with the configuration to use."""
    return [
        Send(
            "work_claim",
            ClaimTask(
                run_id=state["run_id"],
                kind=state["kind"],
                round_id=state["round_id"],
                configuration=state["configuration"],
                claim_id=claim_id,
            ),
        )
        for claim_id in state["claims"]
    ]


def work_claim(state: ClaimTask, runtime: Runtime[Agents]):
    """Work one claim with a free claim agent, and report how it stands."""
    agent = runtime.context.free.get()
    try:
        line = harness.run_claim(
            state["claim_id"],
            state["run_id"],
            agent,
            run_tags(state),
            state["configuration"],
        )
    finally:
        runtime.context.free.put(agent)
    print(line, flush=True)
    return {"results": [line]}


def run_tags(state: ClaimTask) -> str:
    """The claim's tags in Langfuse: its run, and its round if the improver ran it."""
    tags = f"{state['kind']}-{state['run_id']}"
    return f"{tags} round-{state['round_id']}" if state["round_id"] else tags


def leave_in_progress(state: ClaimTask, error: NodeError):
    """Leave a claim in progress for the next dispatch when its retries run out."""
    line = (
        f"{state['claim_id']}  stays in progress for the next dispatch:"
        f" {harness.describe(error.error)}"
    )
    print(line, flush=True)
    return {"results": [line]}


def build_dispatcher():
    """Build the dispatcher graph."""
    builder = StateGraph(Dispatch, context_schema=Agents)
    builder.add_node("list_claims", list_claims)
    builder.add_node(
        "work_claim",
        work_claim,
        retry_policy=RETRY_POLICY,
        # LangGraph injects the NodeError by its type, which its stubs don't describe
        error_handler=leave_in_progress,  # pyright: ignore[reportArgumentType]
    )
    builder.add_edge(START, "list_claims")
    builder.add_conditional_edges("list_claims", fan_out, ["work_claim"])
    builder.add_edge("work_claim", END)
    return builder.compile()


def work_run(
    run: dict[str, Any], concurrency: int, configuration: dict[str, Any]
) -> int:
    """Work a run's claims with up to concurrency claim agents, then finish it."""
    run_id = run["run_id"]
    status = "stopped"
    try:
        build_dispatcher().invoke(
            {
                "run_id": run_id,
                "kind": run["kind"],
                "round_id": run["round_id"] or 0,
                "configuration": configuration,
                "claims": [],
                "results": [],
            },
            config={"max_concurrency": concurrency},
            context=Agents.numbered(concurrency),
        )
        status = "finished"
    finally:
        api.finish_run(run_id, status)
    return run_id


def run_dispatch(concurrency: int) -> int:
    """Dispatch the queue with up to N claim agents at once, on the current version."""
    configuration = api.get_configuration()
    run = api.create_dispatch(
        configuration["version"], concurrency, provider.settings(configuration)
    )
    return work_run(run, concurrency, configuration)


def run_evaluation(
    labelled_set: str,
    tiny: bool,
    concurrency: int,
    version: int = 0,
    round_id: int = 0,
) -> int:
    """Evaluate a version on copies of a labelled set's claims, by the dispatcher.

    Version 0 means the current version, as for an evaluation on the Scoreboard,
    and round 0 an evaluation outside the improver's rounds.
    """
    configuration = (
        api.get_configuration_version(version) if version else api.get_configuration()
    )
    run = api.create_evaluation(
        labelled_set,
        tiny,
        concurrency,
        (configuration["version"], round_id),
        provider.settings(configuration),
    )
    return work_run(run, concurrency, configuration)
