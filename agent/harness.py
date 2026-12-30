"""The harness: runs the claim graph on one claim, and keeps that work safe in code.

run_claim(claim_id, run_id, agent, run_tag, configuration) is the only way the
dispatcher, the service and the command line reach the claim agent. It builds
the claim graph from the version of the configuration it is given. It carries on
a claim that was stopped partway or signed off, and otherwise starts it afresh on
a new thread. A claim that fails with an error of its own is failed and worked
once more. A rate limit, a timeout, running out of credit or an unreachable
provider is let through without settling the claim, so it stays in progress:
the dispatcher retries rate limits and timeouts, carrying the claim on from its
last saved step, and the next dispatch carries on whatever is left. Ctrl-C
leaves the claim where it got to.
"""

import contextvars
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import openai
from dotenv import load_dotenv
from langchain_core.exceptions import (
    ModelConnectionError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from agent import api, checkpoints, claims, provider, tracing
from agent.graph import MAX_MODEL_CALLS, build_claim_graph
from agent.tools import ClaimContext

load_dotenv(override=True)

UNDECIDED = "The agent finished without a decision"
CALLS_USED_UP = f"The agent used its {MAX_MODEL_CALLS} model calls without deciding"
OUT_OF_CREDIT = 402
MAX_ERROR = 1000


def stays_in_progress(error: BaseException) -> bool:
    """Say whether an error isn't the claim's fault, so the claim stays in progress."""
    if isinstance(
        error,
        (
            ModelRateLimitError,
            ModelTimeoutError,
            ModelConnectionError,
            openai.APIConnectionError,
        ),
    ):
        return True
    return isinstance(error, openai.APIStatusError) and error.status_code in (
        OUT_OF_CREDIT,
        429,
    )


Configuration = dict[str, Any]
"""A version of the claim agent's configuration: instructions, model and effort."""


def claim_graph(llm: BaseChatModel | None, configuration: Configuration | None):
    """Build the claim graph from a version, the current one if none, on a saver."""
    configuration = configuration or api.get_configuration()
    return build_claim_graph(
        llm or provider.model(configuration),
        configuration["instructions"],
        checkpoints.saver(),
    )


def invoke_claim_graph(
    context: ClaimContext,
    thread_id: str,
    payload: Any,
    llm: BaseChatModel | None,
    configuration: Configuration | None,
) -> dict[str, Any]:
    """Run the claim graph on a thread, saving every step before the next.

    The time it takes is recorded as one stretch of work, even when it fails.
    It runs in a fresh context, so each claim is a trace of its own in Langfuse,
    in its session, even when the dispatcher runs it.
    """
    work_id = api.start_work(context.claim_id, context.run_id, context.agent)["work_id"]
    try:
        return contextvars.Context().run(
            claim_graph(llm, configuration).invoke,
            payload,
            config={
                "configurable": {"thread_id": thread_id},
                **tracing.trace_config(context.claim_id, thread_id, context.run_tag),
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
    context: ClaimContext | None = None,
    configuration: Configuration | None = None,
) -> str:
    """Start a claim afresh on a new thread with the claim graph; return its line."""
    api.start_claim(claim_id, thread_id)
    context = context or ClaimContext(claim_id)
    payload = first_message(claim_id)
    return reply(invoke_claim_graph(context, thread_id, payload, llm, configuration))


def carry_on_claim(
    claim_id: str,
    llm: BaseChatModel | None = None,
    *,
    context: ClaimContext | None = None,
    configuration: Configuration | None = None,
) -> str:
    """Carry on a claim's thread from its last saved step, on the same attempt."""
    claim = api.get_claim(claim_id)
    thread_id = claim["thread_id"]
    configuration = configuration or api.get_configuration()
    graph = claim_graph(llm, configuration)
    snapshot = graph.get_state({"configurable": {"thread_id": thread_id}})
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
    context = context or ClaimContext(claim_id)
    return reply(invoke_claim_graph(context, thread_id, payload, llm, configuration))


def describe(error: BaseException) -> str:
    """Say why a run failed, in a line for the claim page."""
    if isinstance(error, openai.APIStatusError):
        text = f"{error.status_code}: {error.message}"
    else:
        text = str(error) or type(error).__name__
    return text[:MAX_ERROR]


def work_on(context: ClaimContext, configuration: Configuration) -> str:
    """Carry on a claim with unfinished work, or start it afresh."""
    claim_id = context.claim_id
    if claims.is_unfinished(api.get_claim(claim_id)):
        return carry_on_claim(claim_id, context=context, configuration=configuration)
    return run_claim_graph(
        claim_id, str(uuid.uuid4()), context=context, configuration=configuration
    )


def attempt(context: ClaimContext, configuration: Configuration) -> None:
    """Work a claim once, failing it on an error of its own or with no decision."""
    claim_id = context.claim_id
    try:
        line = work_on(context, configuration)
    except Exception as error:
        if stays_in_progress(error):
            raise
        if claims.is_undecided(api.get_claim(claim_id)):
            api.fail_claim(claim_id, describe(error), True)
        return
    if claims.is_undecided(api.get_claim(claim_id)):
        api.fail_claim(claim_id, line if line == CALLS_USED_UP else UNDECIDED, True)


class AtWork:
    """The claims this process is working, so no claim is worked twice at once."""

    lock = threading.Lock()
    claims: set[str] = set()


@contextmanager
def working_on(claim_id: str) -> Iterator[bool]:
    """Hold a claim while it is worked; say False if it is already being worked."""
    with AtWork.lock:
        free = claim_id not in AtWork.claims
        AtWork.claims.add(claim_id)
    try:
        yield free
    finally:
        if free:
            with AtWork.lock:
                AtWork.claims.discard(claim_id)


def run_claim(
    claim_id: str,
    run_id: int = 0,
    agent: int = 0,
    run_tag: str = "",
    configuration: Configuration | None = None,
) -> str:
    """Work one claim, once more if it fails, and say in a line how it stands.

    It works to the version of the configuration it is given, or, outside a run,
    to the current version.
    """
    context = ClaimContext(claim_id, run_id, agent, run_tag)
    with working_on(claim_id) as free:
        if not free:
            return f"{claim_id}  skipped: the agent is already working it"
        configuration = configuration or api.get_configuration()
        attempt(context, configuration)
        if api.get_claim(claim_id)["status"] == "failed":
            attempt(context, configuration)
        clear_a_held_copy(claim_id)
    return claims.outcome(claim_id)


def clear_a_held_copy(claim_id: str) -> None:
    """Clear the saved progress of an evaluation's copy held for sign-off.

    Nobody signs off a copy, so its approval counts as finished as it stands.
    """
    claim = api.get_claim(claim_id)
    if claim["evaluation_id"] and claim["status"] == "waiting_for_sign_off":
        checkpoints.saver().delete_thread(claim["thread_id"])
