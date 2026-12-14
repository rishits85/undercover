"""The UnderCover Agent."""

import json
import os
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any

import openai
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import SecretStr

from agent.tools import TOOLS, request

load_dotenv(override=True)

RETRY_WAITS = [30, 60, 120, 240, 480]
UNDECIDED = "The agent finished without a decision"
OUT_OF_CREDIT = 402


class StopBatch(Exception):
    """A failure the claims after this one would hit too, so the batch stops."""


@dataclass(frozen=True)
class Provider:
    """Where the agent's model runs: an OpenAI-compatible API."""

    label: str
    base_url: str
    key: str | None
    model: str
    reasoning_effort: str | None = None


def provider() -> Provider:
    """Return the provider named in MODEL_PROVIDER, or OpenRouter by default."""
    name = os.getenv("MODEL_PROVIDER") or "openrouter"
    match name:
        case "openrouter":
            return Provider(
                "OpenRouter",
                "https://openrouter.ai/api/v1",
                "OPENROUTER_API_KEY",
                "deepseek/deepseek-v4.1-flash",
                "low",
            )
        case "ollama":
            return Provider(
                "Ollama",
                os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434/v1",
                None,
                "qwen3.5:4b",
            )
        case "cerebras":
            return Provider(
                "Cerebras",
                "https://api.cerebras.ai/v1",
                "CEREBRAS_API_KEY",
                "gpt-oss-120b",
                "low",
            )
        case "runpod":
            if not os.getenv("MODEL_NAME"):
                raise StopBatch(
                    "Set MODEL_NAME to the model your RunPod endpoint serves,"
                    " such as Qwen/Qwen3-8B."
                )
            endpoint = os.environ["RUNPOD_ENDPOINT_ID"]
            return Provider(
                "RunPod",
                f"https://api.runpod.ai/v2/{endpoint}/openai/v1",
                "RUNPOD_API_KEY",
                os.environ["MODEL_NAME"],
            )
    raise StopBatch(
        f'Unknown MODEL_PROVIDER "{name}": use openrouter, ollama, cerebras or runpod.'
    )


def model() -> ChatOpenAI:
    """Return the provider's model, or the one named in MODEL_NAME."""
    chosen = provider()
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or chosen.model,
        base_url=chosen.base_url,
        api_key=SecretStr(os.environ[chosen.key] if chosen.key else "ollama"),
        reasoning_effort=None if name else chosen.reasoning_effort,
    )


class BackendError(Exception):
    """The backend refused a request the agent's run depends on."""


def call_backend(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its JSON, raising if it refuses."""
    response = request(method, path, body)
    if response.is_error:
        raise BackendError(f"{response.status_code}: {response.json()['detail']}")
    return response.json()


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


def run(claim_id: str, thread_id: str, llm: BaseChatModel | None = None) -> str:
    """Work one claim, recording each step with the backend, and return the reply."""
    call_backend("POST", f"/api/claims/{claim_id}/start", {"thread_id": thread_id})
    instructions = call_backend("GET", "/api/instructions")["claim"]
    agent = create_agent(
        llm or model(),
        tools=TOOLS,
        system_prompt=instructions,
        checkpointer=InMemorySaver(),
    )
    states = agent.stream(
        {"messages": [{"role": "user", "content": f"Claim {claim_id}"}]},
        config={"configurable": {"thread_id": thread_id}},
        stream_mode="values",
    )
    messages = next(states)["messages"]
    for state in states:
        for message in state["messages"][len(messages) :]:
            for kind, content in steps(message):
                call_backend(
                    "POST",
                    f"/api/claims/{claim_id}/steps",
                    {"kind": kind, "content": content},
                )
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
        return f"{error.status_code}: {error.message}"
    return str(error) or type(error).__name__


def attempt(claim_id: str) -> str:
    """Run the agent once on a claim, and record a failure if it doesn't decide."""
    try:
        reply = run(claim_id, str(uuid.uuid4()))
    except BaseException as error:
        if call_backend("GET", f"/api/claims/{claim_id}")["status"] == "in_progress":
            call_backend(
                "POST",
                f"/api/claims/{claim_id}/failure",
                {
                    "error": describe(error),
                    "counts": not isinstance(error, openai.RateLimitError),
                },
            )
        raise
    if call_backend("GET", f"/api/claims/{claim_id}")["status"] == "in_progress":
        call_backend(
            "POST",
            f"/api/claims/{claim_id}/failure",
            {"error": UNDECIDED, "counts": True},
        )
    return reply


def wait_before(retry: int, error: openai.RateLimitError) -> float:
    """Wait as long as the provider asks, up to the longest backoff, or back off."""
    try:
        return min(float(error.response.headers["retry-after"]), RETRY_WAITS[-1])
    except (KeyError, ValueError):
        return RETRY_WAITS[retry]


def work_claim(claim_id: str) -> str:
    """Work one claim, waiting and retrying while the provider limits the rate."""
    chosen = provider()
    retries = 0
    while True:
        try:
            return attempt(claim_id)
        except openai.RateLimitError as error:
            if retries == len(RETRY_WAITS):
                raise StopBatch(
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
                raise StopBatch(
                    f"Out of {chosen.label} credit: stopped at {claim_id}."
                    " Top up, then run again."
                ) from error
            raise
        except openai.APIConnectionError as error:
            raise StopBatch(
                f"Can't reach {chosen.label} at {chosen.base_url}:"
                f" stopped at {claim_id}. Is it running?"
            ) from error


def work_queue() -> None:
    """Work every failed or waiting claim in queue order, printing each decision."""
    outcomes: Counter[str] = Counter()
    for claim in call_backend("GET", "/api/claims"):
        if claim["status"] not in ("failed", "waiting"):
            continue
        claim_id = claim["claim_id"]
        try:
            work_claim(claim_id)
        except StopBatch as stop:
            print(f"{claim_id}  failed", flush=True)
            outcomes["failed"] += 1
            print(stop, flush=True)
            break
        except Exception as error:  # one failed claim shouldn't stop the queue
            print(f"{claim_id}  failed: {describe(error)}", flush=True)
            outcomes["failed"] += 1
            continue
        decision = call_backend("GET", f"/api/claims/{claim_id}")["decision"]
        if decision is None:
            print(f"{claim_id}  undecided", flush=True)
            outcomes["undecided"] += 1
        else:
            outcome = decision["decision"]
            print(f"{claim_id}  {outcome}  ${decision['payout']:,.2f}", flush=True)
            outcomes[outcome] += 1
    counts = ", ".join(f"{outcomes[name]} {name}" for name in sorted(outcomes))
    print(f"Worked {outcomes.total()} claims: {counts or 'none to work'}")
