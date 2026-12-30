"""Where the agent's model runs: an OpenAI-compatible API chosen by MODEL_PROVIDER."""

import os
from dataclasses import dataclass

from langchain_openai import ChatOpenAI
from pydantic import SecretStr


class ProviderError(Exception):
    """The provider settings in the environment can't be used."""


@dataclass(frozen=True)
class Provider:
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
                "openai/gpt-6-luna",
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


def settings() -> tuple[str, str]:
    """Return the model a run uses and its reasoning effort, "none" when unset."""
    chosen = provider()
    name = os.getenv("MODEL_NAME")
    effort = None if name else chosen.reasoning_effort
    return name or chosen.model, effort or "none"


def model() -> ChatOpenAI:
    """Return the provider's model, or the one named in MODEL_NAME."""
    chosen = provider()
    name, effort = settings()
    return ChatOpenAI(
        model=name,
        base_url=chosen.base_url,
        api_key=SecretStr(os.environ[chosen.key] if chosen.key else "ollama"),
        reasoning_effort=None if effort == "none" else effort,
    )
