import pytest

from agent import __main__ as cli
from agent import provider

VERSION = {"version": 1, "model": "openai/gpt-6-luna", "reasoning_effort": "low"}


def settings(llm):
    return (
        llm.openai_api_base,
        llm.openai_api_key.get_secret_value(),
        llm.model_name,
        llm.reasoning_effort,
    )


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "openrouter-key")
    monkeypatch.setenv("CEREBRAS_API_KEY", "cerebras-key")
    monkeypatch.setenv("RUNPOD_API_KEY", "runpod-key")
    monkeypatch.setenv("RUNPOD_ENDPOINT_ID", "abc123")
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)


def test_openrouter_is_the_default(keys):
    assert settings(provider.model(VERSION)) == (
        "https://openrouter.ai/api/v1",
        "openrouter-key",
        "openai/gpt-6-luna",
        "low",
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "openrouter",
            (
                "https://openrouter.ai/api/v1",
                "openrouter-key",
                "openai/gpt-6-luna",
                "low",
            ),
        ),
        ("ollama", ("http://localhost:11434/v1", "ollama", "qwen3.5:4b", None)),
        (
            "cerebras",
            ("https://api.cerebras.ai/v1", "cerebras-key", "gpt-oss-120b", "low"),
        ),
    ],
)
def test_each_provider(monkeypatch, keys, name, expected):
    monkeypatch.setenv("MODEL_PROVIDER", name)
    assert settings(provider.model(VERSION)) == expected


def test_ollama_base_url(monkeypatch, keys):
    monkeypatch.setenv("MODEL_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://gpu-box:11434/v1")
    assert provider.model(VERSION).openai_api_base == "http://gpu-box:11434/v1"


def test_runpod_uses_the_endpoint_and_model_name(monkeypatch, keys):
    monkeypatch.setenv("MODEL_PROVIDER", "runpod")
    monkeypatch.setenv("MODEL_NAME", "Qwen/Qwen3-8B")
    assert settings(provider.model(VERSION)) == (
        "https://api.runpod.ai/v2/abc123/openai/v1",
        "runpod-key",
        "Qwen/Qwen3-8B",
        None,
    )


@pytest.mark.parametrize("name", ["openrouter", "ollama", "cerebras"])
def test_model_name_overrides_the_default(monkeypatch, keys, name):
    monkeypatch.setenv("MODEL_PROVIDER", name)
    monkeypatch.setenv("MODEL_NAME", "some/model")
    llm = provider.model(VERSION)
    assert llm.model_name == "some/model"
    assert llm.reasoning_effort is None


def test_an_unknown_provider_stops(monkeypatch, capsys, keys):
    monkeypatch.setenv("MODEL_PROVIDER", "foo")
    with pytest.raises(provider.ProviderError, match='Unknown MODEL_PROVIDER "foo"'):
        provider.model(VERSION)
    cli.main(["CLM-1001"])
    assert capsys.readouterr().out == (
        'Unknown MODEL_PROVIDER "foo": use openrouter, ollama, cerebras or runpod.\n'
    )


def test_runpod_needs_a_model_name(monkeypatch, capsys, client, keys):
    monkeypatch.setenv("MODEL_PROVIDER", "runpod")
    cli.main(["CLM-1001"])
    assert capsys.readouterr().out == (
        "Set MODEL_NAME to the model your RunPod endpoint serves,"
        " such as Qwen/Qwen3-8B.\n"
    )
    assert client.get("/api/claims/CLM-1001").json()["status"] == "waiting"


def test_a_missing_key_is_named(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "cerebras")
    monkeypatch.delenv("CEREBRAS_API_KEY", raising=False)
    with pytest.raises(KeyError, match="CEREBRAS_API_KEY"):
        provider.model(VERSION)


def test_settings_name_the_model_and_effort(monkeypatch, keys):
    assert provider.settings(VERSION) == ("openai/gpt-6-luna", "low")
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert provider.settings(VERSION) == ("openrouter/free", "default")
    monkeypatch.setenv("MODEL_PROVIDER", "ollama")
    monkeypatch.delenv("MODEL_NAME")
    assert provider.settings(VERSION) == ("qwen3.5:4b", "default")


def test_openrouter_runs_the_versions_model_and_effort(keys):
    version = {"model": "google/gemini-3.5-flash-lite", "reasoning_effort": "minimal"}
    llm = provider.model(version)
    assert (llm.model_name, llm.reasoning_effort) == (
        "google/gemini-3.5-flash-lite",
        "minimal",
    )
    none = provider.model(VERSION | {"reasoning_effort": "none"})
    assert none.reasoning_effort == "none"
