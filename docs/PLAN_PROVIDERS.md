# Plan: running the agent on other model providers

## The request

The agent in `agent/main.py` runs only on OpenRouter today. It should also run on three other platforms, chosen when the command runs:

1. **Ollama**: a local Ollama server on this machine
2. **Cerebras**: Cerebras's hosted inference, with `CEREBRAS_API_KEY` from `.env`
3. **RunPod**: an open model that we serve ourselves on RunPod

OpenRouter stays the default, so `uv run -m agent` behaves exactly as it does today when nothing new is set.

The plan builds this in five phases. Each one leaves `npm run check` green and is committed before the next starts.

## Why this is a small change

Each of the three platforms serves an **OpenAI-compatible API**, the same kind OpenRouter serves. The agent already talks to OpenRouter through LangChain's `ChatOpenAI` with a `base_url`, so the only thing that changes per platform is three settings: the base URL, the API key and the model name. `create_agent`, the five tools, the step recording, the runner and the dashboard don't change at all.

| Provider | Base URL | Key | Default model |
| --- | --- | --- | --- |
| `openrouter` (default) | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `openai/gpt-6-luna`, low reasoning effort |
| `ollama` | `http://localhost:11434/v1`, or `OLLAMA_BASE_URL` | none (Ollama ignores it; we send `ollama`) | `qwen3.5:4b` |
| `cerebras` | `https://api.cerebras.ai/v1` | `CEREBRAS_API_KEY` | `gpt-oss-120b` |
| `runpod` | `https://api.runpod.ai/v2/<RUNPOD_ENDPOINT_ID>/openai/v1` | `RUNPOD_API_KEY` | the model the endpoint serves, set in `MODEL_NAME` |

Choices behind the defaults, checked on December 7, 2026:

- **Ollama: `qwen3.5:4b`.** It's already pulled, `ollama show` lists `tools` among its capabilities, and at 4 GB it runs comfortably on a laptop. `gemma4:e4b` and `gemma4:e2b-it-qat` also support tools and can be picked with `MODEL_NAME`. A 4B model is a real step down from GPT-6 Luna, so we expect weaker decisions; this is about running locally for free, not matching quality.
- **Cerebras: `gpt-oss-120b`.** Your key lists two models, `gpt-oss-120b` and `qwen-3.8-27b`. `gpt-oss-120b` is the stronger tool caller and supports reasoning effort, so it gets `low` like the default, matching how GPT-6 Luna runs.
- **RunPod: a Serverless vLLM endpoint.** RunPod offers Pods (a GPU machine you rent by the hour, billed while it's on) and Serverless endpoints (billed per second of work, scaling to zero when idle). For a command we run by hand now and then, Serverless is cheaper and needs nothing turned off afterwards. RunPod's vLLM worker serves an OpenAI-compatible API at the URL above. We'd serve `Qwen/Qwen3-8B` on a 24 GB GPU, with vLLM's tool calling turned on (`ENABLE_AUTO_TOOL_CHOICE=true`, `TOOL_CALL_PARSER=hermes`); without that setting the model can't call tools and the agent can't work a claim. The exact GPU and model are confirmed against RunPod's live stock in Phase 4.

## Design

### Choosing the provider

A new environment variable, `MODEL_PROVIDER`, picks the provider: `openrouter`, `ollama`, `cerebras` or `runpod`. Unset means `openrouter`. `MODEL_NAME` keeps its meaning, overriding the provider's default model. This follows the pattern the agent already uses for `MODEL_NAME`, works the same in `.env` or in the shell, and needs no change to the command line:

```bash
MODEL_PROVIDER=ollama uv run -m agent CLM-1001
MODEL_PROVIDER=cerebras uv run -m agent
```

On Windows PowerShell: `$env:MODEL_PROVIDER="ollama"; uv run -m agent CLM-1001`.

An unknown provider stops the command at once with `Unknown MODEL_PROVIDER "foo": use openrouter, ollama, cerebras or runpod.` A missing key raises the usual `KeyError` naming the variable, as `OPENROUTER_API_KEY` does today. `runpod` with no `MODEL_NAME` stops with a line saying to set it to the endpoint's model.

### In the code

In `agent/main.py`, a small `Provider` dataclass (name, base URL, key variable, default model, reasoning effort) and a `PROVIDERS` table replace `OPENROUTER_BASE_URL` and `DEFAULT_MODEL`. `model()` looks up the provider and builds `ChatOpenAI` from it, as it does now. No new dependency: `langchain-openai` covers all four. (We use `ChatOpenAI` rather than `langchain-ollama`'s `ChatOllama` so every provider goes through the same client and the same error types.)

### Errors and the queue run

The retry rules in `docs/PLAN_RETRY.md` stay as they are, because they are written against the OpenAI client's errors, which every provider raises through `ChatOpenAI`:

- **429**: Cerebras limits requests and tokens per minute and returns 429 with a `Retry-After`-style header, so the existing backoff applies unchanged. RunPod can return 429 when its queue is full.
- **402**: OpenRouter-specific in practice. The stop message names the provider in use: `Out of Cerebras credit: stopped at CLM-1007. Top up, then run again.`, and the rate-limit message likewise.
- **Can't connect** (new): when Ollama isn't running, every claim would fail the same way, so an `APIConnectionError` stops the batch, as a 402 does: `Can't reach Ollama at http://localhost:11434/v1: stopped at CLM-1001. Is it running?` The claim is marked failed, so the next run picks it up.

### Not changing

- The dashboard, the backend and the agent's instructions.
- `data/evals/` stays unopened; comparing the providers' decisions with the handlers' is not part of this plan.
- Nothing is created on RunPod without your go-ahead (see Phase 4).

### Live checks without touching your claims

Live runs work real claims, and a claim that's already decided can't be worked again. So each live check runs against a separate database: stop `npm run dev`, start the backend with `UNDERCOVER_DB` pointing at a scratch file, seed it with `uv run -m backend.seed`, and run the agent on one or a few claims. Your `undercover.db` is untouched. (The agent always reaches the backend on port 8000, which is why `npm run dev` has to be stopped for the check.)

## Phases

### Phase 1: providers in the code

Add `MODEL_PROVIDER`, the `PROVIDERS` table and the new `model()`, with tests. Tests never call a model: they check the `ChatOpenAI` that `model()` builds.

- [x] With `MODEL_PROVIDER` unset, `model()` builds the same client as today: OpenRouter's URL, `OPENROUTER_API_KEY`, `openai/gpt-6-luna`, reasoning effort `low`.
- [x] For `ollama`, `cerebras` and `runpod`, a test checks the base URL, key and model `model()` uses, including `OLLAMA_BASE_URL` and the RunPod URL built from `RUNPOD_ENDPOINT_ID`.
- [x] `MODEL_NAME` overrides each provider's default model, and turns reasoning effort off as it does today.
- [x] An unknown `MODEL_PROVIDER` and `runpod` without `MODEL_NAME` each fail with the message in the design; a test checks both.
- [x] A test checks `cerebras` without `CEREBRAS_API_KEY` raises a `KeyError` naming it.
- [x] Every existing agent test passes unchanged.
- [x] `npm run check` is green, with coverage at or above 80%.

### Phase 2: errors that name the provider

- [x] The 429 and 402 stop messages name the provider in use; the existing retry tests are updated and pass, and a new test checks a Cerebras 402 message.
- [x] An `APIConnectionError` during a queue run marks the claim failed with a readable error, prints the "Can't reach" line and stops the batch; a test with a stub model that raises it checks all three, and that later claims stay waiting.
- [x] `uv run -m agent CLM-1001` with the stub raising a connection error prints the same line and exits without a traceback.
- [x] `npm run check` is green.

### Phase 3: Ollama and Cerebras live

Both platforms are ready now, so they're checked together, on the scratch database.

- [x] `ollama list` shows `qwen3.5:4b`, and `curl http://localhost:11434/v1/models` answers.
- [x] `MODEL_PROVIDER=ollama uv run -m agent CLM-1001` records a decision; the claim page in the browser (checked with a Playwright script, as the MCP server wasn't connected) shows the agent's tool calls and its decision.
- [x] With Ollama unreachable (checked by pointing `OLLAMA_BASE_URL` at a port with nothing on it, rather than stopping your Ollama), the same command prints the "Can't reach Ollama" line, and the claim page shows it as failed with that error.
- [x] `MODEL_PROVIDER=cerebras uv run -m agent CLM-1002` records a decision, and its steps appear on the claim page.
- [x] `MODEL_PROVIDER=cerebras uv run -m agent` works the first five waiting claims (or the whole queue if the rate limit allows), printing each decision and the count; any 429 is waited out as the retry plan describes. The time taken is noted for `docs/STATUS.md`.
- [x] Your `undercover.db` has the same claim statuses after the checks as before.

Results on December 7, 2026: Ollama with `qwen3.5:4b` approved CLM-1001 for $420.00 in 24 seconds. Cerebras with `gpt-oss-120b` worked the other 20 waiting claims in 39 seconds with no rate limiting: 13 approve, 3 decline, 1 refer and 3 undecided. `gpt-oss-120b` sometimes writes its decision as a message instead of calling `record_decision` (4 of 24 runs). The runner marks those claims failed, and the next run picked up 2 of the 3. `qwen-3.8-27b` decided both claims it was tried on.

### Phase 4: RunPod live

This phase creates a paid resource, so it starts by asking you. Nothing is created until you say so.

- [ ] You've agreed to create the endpoint, and `RUNPOD_API_KEY` is in `.env` (from RunPod's settings page; we'd add it only with your go-ahead, or you paste it in yourself).
- [ ] A Serverless vLLM endpoint serving `Qwen/Qwen3-8B` with tool calling on is created with min workers 0, so it costs nothing while idle; its id goes in `.env` as `RUNPOD_ENDPOINT_ID`.
- [ ] `curl https://api.runpod.ai/v2/$RUNPOD_ENDPOINT_ID/openai/v1/models` with the key lists the model (the first call may take a minute or two while a worker starts).
- [ ] `MODEL_PROVIDER=runpod MODEL_NAME=Qwen/Qwen3-8B uv run -m agent CLM-1003` records a decision, and its steps appear on the claim page.
- [ ] Afterwards the endpoint shows no running workers. Whether to keep it (free while idle) or delete it is your call; we don't delete it unless you ask.

### Phase 5: documents and the full check

- [x] `docs/TECH_STACK.md` describes the four providers and `MODEL_PROVIDER`.
- [x] `docs/STATUS.md` gives the command for each provider (for macOS and PowerShell), the keys each needs, and the results of the live runs in Phases 3 and 4.
- [x] `.env.example` (created if missing) lists `MODEL_PROVIDER`, `MODEL_NAME`, `OLLAMA_BASE_URL`, `CEREBRAS_API_KEY`, `RUNPOD_API_KEY` and `RUNPOD_ENDPOINT_ID` with no values.
- [x] `npm run check` passes in full, including the Playwright tests.
