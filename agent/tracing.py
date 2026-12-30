"""Tracing in Langfuse: each claim's work goes in one session, named after its thread.

Tracing is on when the Langfuse keys are in the environment, and off otherwise,
as in the tests.
"""

import os

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.runnables import RunnableConfig
from langfuse import get_client
from langfuse.langchain import CallbackHandler


def is_on() -> bool:
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))


def handler() -> BaseCallbackHandler:
    """Return Langfuse's LangChain handler; the tests replace this."""
    return CallbackHandler()


def session_id(claim_id: str, thread_id: str) -> str:
    return f"{claim_id} {thread_id}"


def trace_config(claim_id: str, thread_id: str, run_tag: str) -> RunnableConfig:
    """Return the config that traces one run on a claim, empty when tracing is off.

    The trace goes in the claim's session, tagged with its dispatch or evaluation
    so a whole run can be found together, and with its round if the improver ran
    it: run_tag holds the tags, separated by spaces.
    """
    if not is_on():
        return {}
    metadata: dict[str, object] = {
        "langfuse_session_id": session_id(claim_id, thread_id)
    }
    if run_tag:
        metadata["langfuse_tags"] = run_tag.split()
    return {"callbacks": [handler()], "run_name": claim_id, "metadata": metadata}


def improver_trace_config(round_id: int, started_at: str) -> RunnableConfig:
    """Return the config that traces the improver's work on a round, in one session.

    Every stretch of a round's work goes in the session named after the round,
    with its start, since round ids start again after a reseed.
    """
    if not is_on():
        return {}
    metadata: dict[str, object] = {
        "langfuse_session_id": f"Improvement round {round_id} {started_at}",
        "langfuse_tags": [f"round-{round_id}"],
    }
    return {
        "callbacks": [handler()],
        "run_name": f"Improver round {round_id}",
        "metadata": metadata,
    }


def flush_traces() -> None:
    """Send any buffered traces to Langfuse before the process ends."""
    if is_on():
        get_client().flush()
