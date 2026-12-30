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
    so a whole run can be found together.
    """
    if not is_on():
        return {}
    metadata: dict[str, object] = {
        "langfuse_session_id": session_id(claim_id, thread_id)
    }
    if run_tag:
        metadata["langfuse_tags"] = [run_tag]
    return {"callbacks": [handler()], "run_name": claim_id, "metadata": metadata}


def flush_traces() -> None:
    """Send any buffered traces to Langfuse before the process ends."""
    if is_on():
        get_client().flush()
