"""Where the agent's model runs: an OpenAI-compatible API chosen by MODEL_PROVIDER.

On OpenRouter the claim agent runs the model and reasoning effort of the
configuration's version it is given. Another provider runs its own model.
MODEL_NAME, when set, picks the model everywhere, at the provider's default
reasoning effort, recorded as "default".
"""

import os
from dataclasses import dataclass
from typing import Any

from langchain_openai import ChatOpenAI
from pydantic import SecretStr

DEFAULT_EFFORT = "default"
"""No reasoning effort set, so the provider's own default applies."""


class ProviderError(Exception):
    """The provider settings in the environment can't be used."""


@dataclass(frozen=True)
class Provider:
    label: str
    base_url: str
    key: str | None
    model: str | None
    """The model it runs, or None to run the configuration's."""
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
                None,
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
                raise ProviderError(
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
    raise ProviderError(
        f'Unknown MODEL_PROVIDER "{name}": use openrouter, ollama, cerebras or runpod.'
    )


def settings(configuration: dict[str, Any]) -> tuple[str, str]:
    """Return the model a run uses and its reasoning effort, given its version."""
    if name := os.getenv("MODEL_NAME"):
        return name, DEFAULT_EFFORT
    chosen = provider()
    if chosen.model is None:
        return configuration["model"], configuration["reasoning_effort"]
    return chosen.model, chosen.reasoning_effort or DEFAULT_EFFORT


def model(configuration: dict[str, Any]) -> ChatOpenAI:
    """Return the model a run uses, given the version of the configuration."""
    chosen = provider()
    name, effort = settings(configuration)
    return ChatOpenAI(
        model=name,
        base_url=chosen.base_url,
        api_key=SecretStr(os.environ[chosen.key] if chosen.key else "ollama"),
        reasoning_effort=None if effort == DEFAULT_EFFORT else effort,
    )


IMPROVER_MODEL = "openai/gpt-6-luna"
IMPROVER_EFFORT = "medium"


def improver_model() -> ChatOpenAI:
    """Return the improver's model: Luna at medium effort, or MODEL_NAME."""
    chosen = provider()
    name = os.getenv("MODEL_NAME") or chosen.model or IMPROVER_MODEL
    effort = None if os.getenv("MODEL_NAME") or chosen.model else IMPROVER_EFFORT
    return ChatOpenAI(
        model=name,
        base_url=chosen.base_url,
        api_key=SecretStr(os.environ[chosen.key] if chosen.key else "ollama"),
        reasoning_effort=effort,
        timeout=300,
    )
