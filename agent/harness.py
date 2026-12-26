"""The harness: runs the claim graph on one claim, and keeps that work safe in code.

run_claim(claim_id) works one claim: it carries on a claim that was stopped
partway or signed off, and otherwise starts it afresh on a new thread. It records
a failure when the work raises or ends without a decision, and waits out rate
limits. Ctrl-C leaves the claim where it got to, for the next run to carry on.
The queue agent, in agent/orchestrator.py, hands each claim to run_claim.
"""

import contextvars
import time
import uuid
from typing import Any

import openai
from dotenv import load_dotenv
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from agent import api, checkpoints, claims, provider, tracing
from agent.graph import MAX_MODEL_CALLS, build_claim_graph
from agent.tools import ClaimContext

load_dotenv(override=True)

RETRY_WAITS = [30, 60, 120, 240, 480]
UNDECIDED = "The agent finished without a decision"
CALLS_USED_UP = f"The agent used its {MAX_MODEL_CALLS} model calls without deciding"
OUT_OF_CREDIT = 402
MAX_ERROR = 1000


class StopRun(Exception):
    """A failure every later claim would hit too, so the run stops."""


def claim_graph(llm: BaseChatModel | None):
    """Build the claim graph on this process's saver."""
    return build_claim_graph(
        llm or provider.model(), api.get_instructions()["claim"], checkpoints.saver()
    )


def invoke_claim_graph(
    context: ClaimContext, thread_id: str, payload: Any, llm: BaseChatModel | None
) -> dict[str, Any]:
    """Run the claim graph on a thread, saving every step before the next.

    The time it takes is recorded as one stretch of work, even when it fails.
    It runs in a fresh context, so each claim is a trace of its own in Langfuse,
    in its session, even when the dispatcher runs it.
    """
    work_id = api.start_work(context.claim_id, context.run_id, context.agent)["work_id"]
    try:
        return contextvars.Context().run(
            claim_graph(llm).invoke,
            payload,
            config={
                "configurable": {"thread_id": thread_id},
                **tracing.trace_config(context.claim_id, thread_id),
            },
            context=context,
            durability="sync",
        )
    finally:
        api.finish_work(work_id)


def first_message(claim_id: str) -> dict[str, Any]:
    return {"messages": [HumanMessage(f"Claim {claim_id}")], "model_calls": 0}


def reply(state: dict[str, Any]) -> str:
    """Return the agent's last words, or a line on where the graph stopped."""
    if state.get("__interrupt__"):
        return "Waiting for a handler's sign-off"
    if state.get("model_calls", 0) >= MAX_MODEL_CALLS:
        return CALLS_USED_UP
    texts = [m.text for m in state["messages"] if isinstance(m, AIMessage) and m.text]
    return texts[-1] if texts else ""


def run_claim_graph(
    claim_id: str,
    thread_id: str,
    llm: BaseChatModel | None = None,
    *,
    run_id: int = 0,
    agent: int = 0,
) -> str:
    """Start a claim afresh on a new thread with the claim graph; return its line."""
    api.start_claim(claim_id, thread_id)
    context = ClaimContext(claim_id, run_id, agent)
    return reply(invoke_claim_graph(context, thread_id, first_message(claim_id), llm))


def carry_on_claim(
    claim_id: str,
    llm: BaseChatModel | None = None,
    *,
    run_id: int = 0,
    agent: int = 0,
) -> str:
    """Carry on a claim's thread from its last saved step, on the same attempt."""
    claim = api.get_claim(claim_id)
    thread_id = claim["thread_id"]
    snapshot = claim_graph(llm).get_state({"configurable": {"thread_id": thread_id}})
    payload: Any = None
    if not snapshot.values:
        payload = first_message(claim_id)
    elif snapshot.interrupts:
        signed_off_by = (claim["decision"] or {}).get("signed_off_by")
        if not signed_off_by:
            return "Waiting for a handler's sign-off"
        payload = Command(resume={"handler": signed_off_by})
    elif not snapshot.next:
        return ""
    context = ClaimContext(claim_id, run_id, agent)
    return reply(invoke_claim_graph(context, thread_id, payload, llm))


def sleep(seconds: float) -> None:
    """Wait before a retry; the tests replace this so they never wait."""
    time.sleep(seconds)


def describe(error: BaseException) -> str:
    """Say why a run failed, in a line for the claim page."""
    if isinstance(error, openai.APIStatusError):
        text = f"{error.status_code}: {error.message}"
    else:
        text = str(error) or type(error).__name__
    return text[:MAX_ERROR]


def work_on(claim_id: str) -> str:
    """Carry on a claim with unfinished work, or start it afresh."""
    if claims.is_unfinished(api.get_claim(claim_id)):
        return carry_on_claim(claim_id)
    return run_claim_graph(claim_id, str(uuid.uuid4()))


def attempt(claim_id: str) -> str:
    """Work a claim once, and record a failure if it raises or doesn't decide."""
    try:
        line = work_on(claim_id)
    except Exception as error:
        if claims.is_undecided(api.get_claim(claim_id)):
            counts = not isinstance(error, openai.RateLimitError)
            api.fail_claim(claim_id, describe(error), counts)
        raise
    if claims.is_undecided(api.get_claim(claim_id)):
        api.fail_claim(claim_id, line if line == CALLS_USED_UP else UNDECIDED, True)
    return line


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
