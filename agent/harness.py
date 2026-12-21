"""The harness: builds and runs the two agents, and keeps a run safe in code.

run_claim(claim_id) works one claim with a new claim agent, records a failure
when it doesn't decide, and waits out rate limits. run_orchestrator(cap) runs
the orchestrator over the queue, handing each claim to run_claim.
"""

import json
import time
import uuid
from collections import Counter
from typing import Any

import openai
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallRequest, ToolErrorMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from agent import api, claims, provider, tracing
from agent.tools import CLAIM_TOOLS, QUEUE_TOOLS, ClaimContext, RunContext

load_dotenv(override=True)

RETRY_WAITS = [30, 60, 120, 240, 480]
UNDECIDED = "The agent finished without a decision"
OUT_OF_CREDIT = 402
MAX_ERROR = 1000


class StopRun(Exception):
    """A failure every later claim would hit too, so the run stops."""


def report_refusals(error: Exception, _: ToolCallRequest) -> str | None:
    """Give the model the backend's reason when it refuses a tool's request."""
    if isinstance(error, api.BackendError):
        return f"Refused with status {error}"
    return None


def claim_agent(llm: BaseChatModel, instructions: str):
    """Build a claim agent with an empty history, scoped to one claim."""
    return create_agent(
        llm,
        tools=CLAIM_TOOLS,
        system_prompt=instructions,
        middleware=[ToolErrorMiddleware[Any, ClaimContext](report_refusals)],
        context_schema=ClaimContext,
        checkpointer=InMemorySaver(),
    )


def orchestrator_agent(llm: BaseChatModel, instructions: str):
    """Build the orchestrator for one run of the queue."""
    return create_agent(
        llm,
        tools=QUEUE_TOOLS,
        system_prompt=instructions,
        middleware=[ToolErrorMiddleware[Any, RunContext](report_refusals)],
        context_schema=RunContext,
        checkpointer=InMemorySaver(),
    )


def steps(message: AnyMessage) -> list[tuple[str, str]]:
    """Turn one message from the agent's run into steps for the dashboard."""
    if isinstance(message, ToolMessage):
        return [("tool_result", f"{message.name}: {message.text}")]
    found = []
    if message.text:
        found.append(("message", message.text))
    if isinstance(message, AIMessage):
        for call in message.tool_calls:
            args = ", ".join(f"{k}={json.dumps(v)}" for k, v in call["args"].items())
            found.append(("tool_call", f"{call['name']}({args})"))
    return found


def run_claim_agent(
    claim_id: str, thread_id: str, llm: BaseChatModel | None = None
) -> str:
    """Work one claim with a new claim agent, recording each step; return its line."""
    api.start_claim(claim_id, thread_id)
    agent = claim_agent(llm or provider.model(), api.get_instructions()["claim"])
    states = agent.stream(
        {"messages": [{"role": "user", "content": f"Claim {claim_id}"}]},
        config={
            "configurable": {"thread_id": thread_id},
            **tracing.trace_config(claim_id, thread_id),
        },
        context=ClaimContext(claim_id),
        stream_mode="values",
    )
    messages = next(states)["messages"]
    for state in states:
        for message in state["messages"][len(messages) :]:
            for kind, content in steps(message):
                api.record_step(claim_id, kind, content)
        messages = state["messages"]
    return messages[-1].text


def sleep(seconds: float) -> None:
    """Wait before a retry; the tests replace this so they never wait."""
    time.sleep(seconds)


def describe(error: BaseException) -> str:
    """Say why a run failed, in a line for the claim page."""
    if isinstance(error, KeyboardInterrupt):
        return "Stopped by the user"
    if isinstance(error, openai.APIStatusError):
        text = f"{error.status_code}: {error.message}"
    else:
        text = str(error) or type(error).__name__
    return text[:MAX_ERROR]


def is_in_progress(claim_id: str) -> bool:
    return api.get_claim(claim_id)["status"] == "in_progress"


def attempt(claim_id: str) -> str:
    """Run a claim agent once, and record a failure if it doesn't decide."""
    try:
        reply = run_claim_agent(claim_id, str(uuid.uuid4()))
    except BaseException as error:
        if is_in_progress(claim_id):
            counts = not isinstance(error, openai.RateLimitError)
            api.fail_claim(claim_id, describe(error), counts)
        raise
    if is_in_progress(claim_id):
        api.fail_claim(claim_id, UNDECIDED, True)
    return reply


def wait_before(retry: int, error: openai.RateLimitError) -> float:
    """Wait as long as the provider asks, up to the longest backoff, or back off."""
    try:
        return min(float(error.response.headers["retry-after"]), RETRY_WAITS[-1])
    except (KeyError, ValueError):
        return RETRY_WAITS[retry]


def run_claim(claim_id: str) -> str:
    """Work one claim, waiting and retrying while the provider limits the rate."""
    chosen = provider.provider()
    retries = 0
    while True:
        try:
            return attempt(claim_id)
        except openai.RateLimitError as error:
            if retries == len(RETRY_WAITS):
                raise StopRun(
                    f"Rate limited by {chosen.label}: stopped at {claim_id}."
                    " Run again later to pick up from there."
                ) from error
            wait = wait_before(retries, error)
            retries += 1
            print(
                f"{claim_id}  rate limited, retrying in {wait:g}s"
                f" (retry {retries} of {len(RETRY_WAITS)})",
                flush=True,
            )
            sleep(wait)
        except openai.APIStatusError as error:
            if error.status_code == OUT_OF_CREDIT:
                raise StopRun(
                    f"Out of {chosen.label} credit: stopped at {claim_id}."
                    " Top up, then run again."
                ) from error
            raise
        except openai.APIConnectionError as error:
            raise StopRun(
                f"Can't reach {chosen.label} at {chosen.base_url}:"
                f" stopped at {claim_id}. Is it running?"
            ) from error


def hand_off(claim_id: str, outcomes: dict[str, str]) -> str:
    """Work a claim for the orchestrator and report a line; only StopRun escapes."""
    error = None
    try:
        run_claim(claim_id)
    except StopRun:
        outcomes[claim_id] = "failed"
        raise
    except Exception as failure:  # one bad claim mustn't stop the run
        error = describe(failure)
    claims.settle(claim_id)
    outcomes[claim_id], line = claims.outcome(claim_id, error)
    print(line, flush=True)
    return line


def fail_leftover_claims() -> None:
    """Fail any claim a killed run left in progress, so it is tried again."""
    for claim in api.list_claims():
        if claim["status"] == "in_progress":
            api.fail_claim(claim["claim_id"], "The run was interrupted", True)


def stop_run(run: RunContext, reason: str) -> None:
    """End a run that the orchestrator didn't finish, saying why."""
    if run.summary is None:
        api.finish_run(run.run_id, "stopped", reason)


def run_orchestrator(cap: int, llm: BaseChatModel | None = None) -> None:
    """Run the orchestrator once over the queue, working at most cap claims."""
    fail_leftover_claims()
    outcomes: dict[str, str] = {}
    run = RunContext(
        run_id=api.start_run(cap)["run_id"],
        cap=cap,
        hand_off=lambda claim_id: hand_off(claim_id, outcomes),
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
