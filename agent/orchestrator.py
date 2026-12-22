"""The queue agent: one run over the queue, handing each claim to the harness.

run_orchestrator(cap) first carries on the claims an earlier run stopped partway
or a handler signed off, then runs the queue agent, a create_agent agent whose
tools hand each claim to harness.run_claim. It closes a run that was stopped
before it finished, and ends its own run as stopped when it can't go on.
"""

from collections import Counter
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallRequest, ToolErrorMiddleware
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.memory import InMemorySaver

from agent import api, claims, harness, provider
from agent.harness import StopRun, describe
from agent.tools import QUEUE_TOOLS, RunContext


def report_refusals(error: Exception, _: ToolCallRequest) -> str | None:
    """Give the model the backend's reason when it refuses a tool's request."""
    if isinstance(error, api.BackendError):
        return f"Refused with status {error}"
    return None


def orchestrator_agent(llm: BaseChatModel, instructions: str):
    """Build the queue agent for one run of the queue."""
    return create_agent(
        llm,
        tools=QUEUE_TOOLS,
        system_prompt=instructions,
        middleware=[ToolErrorMiddleware[Any, RunContext](report_refusals)],
        context_schema=RunContext,
        checkpointer=InMemorySaver(),
    )


def hand_off(claim_id: str, outcomes: dict[str, str]) -> str:
    """Work a claim and report a line; only StopRun and Ctrl-C escape."""
    error = None
    try:
        harness.run_claim(claim_id)
    except StopRun:
        outcomes[claim_id] = "failed"
        raise
    except Exception as failure:  # one bad claim mustn't stop the run
        error = describe(failure)
    outcomes[claim_id], line = claims.outcome(claim_id, error)
    print(line, flush=True)
    return line


def carry_on_stopped_claims(outcomes: dict[str, str]) -> None:
    """Carry on every claim an earlier run stopped partway or a handler signed off."""
    for claim_id in claims.claims_to_carry_on():
        hand_off(claim_id, outcomes)


def stop_run(run: RunContext, reason: str) -> None:
    """End a run that the orchestrator didn't finish, saying why."""
    if run.summary is None:
        api.finish_run(run.run_id, "stopped", reason)


def run_orchestrator(cap: int, llm: BaseChatModel | None = None) -> None:
    """Carry on stopped claims, then run the queue agent once, working at most cap."""
    outcomes: dict[str, str] = {}
    stopped_run = claims.unfinished_run()
    try:
        carry_on_stopped_claims(outcomes)
    except StopRun as stop:
        print(stop, flush=True)
        return
    run = RunContext(
        run_id=api.start_run(cap)["run_id"],
        cap=cap,
        hand_off=lambda claim_id: hand_off(claim_id, outcomes),
    )
    if stopped_run is not None:
        api.finish_run(
            stopped_run,
            "stopped",
            f"Stopped before it finished. Run {run.run_id} carried on its claims.",
        )
    agent = orchestrator_agent(llm or provider.model(), api.get_instructions()["queue"])
    limit = f"at most {cap} claims" if cap else "no cap on the number of claims"
    try:
        agent.invoke(
            {
                "messages": [
                    {"role": "user", "content": f"Run the queue, with {limit}."}
                ]
            },
            config={"configurable": {"thread_id": f"run-{run.run_id}"}},
            context=run,
        )
        stop_run(run, "The agent ended without finishing the run")
    except StopRun as stop:
        stop_run(run, str(stop))
        print(stop, flush=True)
    except KeyboardInterrupt:
        stop_run(run, "Stopped by the user")
        raise
    except Exception as error:
        stop_run(run, f"The run stopped: {describe(error)}")
        print(f"The run stopped: {describe(error)}", flush=True)
    totals = Counter(outcomes.values())
    counts = ", ".join(f"{totals[name]} {name}" for name in sorted(totals))
    print(f"Worked {totals.total()} claims: {counts or 'none to work'}")
    if run.summary is not None:
        print(run.summary)
