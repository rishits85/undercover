# Tech stack

- `backend/`: FastAPI and SQLite. Every API operation has an `operation_id`, a one-line docstring and no optional inputs. Paying a claim is a separate operation that takes the amount.
- `agent/`: LangChain's `create_agent` on OpenRouter, with one entry point that takes a claim id and a thread id. It reaches claims and its instructions only through the backend's API. It uses `openai/gpt-6-luna` with low reasoning effort by default, or the model in the environment variable `MODEL_NAME` if set, such as `openrouter/free`. When OpenRouter limits the rate (429), the queue run backs off and retries; when it is out of credit (402), the run stops. `MODEL_PROVIDER` picks where the model runs, all through `ChatOpenAI` against an OpenAI-compatible API: `openrouter` (the default), `ollama` (a local Ollama server, `qwen3.5:4b` by default, at `OLLAMA_BASE_URL` if set), `cerebras` (`gpt-oss-120b` with low reasoning effort, key `CEREBRAS_API_KEY`) or `runpod` (a RunPod Serverless vLLM endpoint, `RUNPOD_ENDPOINT_ID` and `RUNPOD_API_KEY`, with the model it serves in `MODEL_NAME`). When the provider can't be reached, the run stops.
- `dashboard/`: React, Vite and TypeScript.
- `e2e/`: Playwright tests.
- `data/`: the business data the backend starts from. The agent never sees `data/evals/`, which holds the answer key.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. The OpenRouter key is `OPENROUTER_API_KEY` in `.env`.
