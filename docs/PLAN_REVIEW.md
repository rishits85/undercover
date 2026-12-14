# Plan: the review fixes

## The request

`docs/human_review.md` raises eight issues in `agent/` and `backend/`, and asks that everything from here on meets `docs/CODE_STANDARDS.md` (rules 7 to 16) and `docs/PROCESS.md`. For each issue: verify it, search the whole repo for the same pattern, fix every instance with tests, and report. This plan comes first. I have changed no code, and I will not until you have reviewed it.

The first look below is read only: I read the code, ran greps, and sent hostile input to a scratch backend on its own database. The full verification, with evidence, is the first step of each phase and goes in the report at the end.

## What I found so far

| # | Issue | Real? | Evidence |
| --- | --- | --- | --- |
| 1 | SQL from endpoints | Partly | All 37 `execute` calls use fixed strings with `?` parameters, so there is no injection. The one f-string SQL is the `only` test fixture, which builds `?` marks from a count. But 30 queries sit in `backend/main.py` endpoints, and input checks are thin: a section number of `99999999999999999999` returns a 500, a 1 MB `thread_id`, a 100,000 character to-do text, a payout of `1e308` and a cap of 99,999,999,999 are all accepted. Ids with quotes (`CLM-1001' OR '1'='1`) get a plain 404, and a negative cap, a string cap and a bad step kind get a 422. |
| 2 | Two ways to call the backend | Yes | `call_backend` (raises `BackendError`) is used 21 times. `request` and `reply` in `agent/tools.py` (return text, never raise) are used 7 times. Both build their own client, and `BACKEND_URL` and the 30 second timeout are in `tools.py` only. |
| 3 | Orchestrator coupled to `main` | Yes | `orchestrator.py` imports `main`, `BackendError`, `StopBatch`, `call_backend` and `describe` from it. `main.py` imports `tools`, and `__main__.py` imports both. There is no cycle yet, but `main.py` is the provider setup, the claim agent, the retry loop and the shared helpers in one file. 35 test lines patch `main` to reach the orchestrator's behavior. |
| 4 | Tools in two places | Yes | 7 tools in `agent/tools.py`, 4 more built inside `make_tools` in `orchestrator.py`. |
| 5 | String literals | Yes | `/api/` appears in 40 files, most of all `backend/main.py` (21), the backend tests (about 75) and the agent (27). `BACKEND_URL`, the Ollama URL, the provider URLs, the model name, `RETRY_WAITS` and `REFRESH_MS` are each written once in code, but the statuses and decisions are repeated as strings in the backend, agent, dashboard and tests. Routes are written by hand in the dashboard's `api.ts` and again in every test. |
| 6 | Prompt is a script | Yes | `instructions_claim.md` has 9 numbered steps and `instructions_queue.md` has 5, and between them they name 35 tools or code terms. Renaming a tool leaves the prompt stale and nothing fails. |
| 7 | Confusing names | Yes | `work_claim` is a function in `main.py` and a tool in the orchestrator. The tool names `get_claim`, `get_policy`, `get_claim_history`, `list_sections`, `get_section`, `pay_claim` and `record_decision` are also endpoint function names in `backend/main.py`. `run` is a function in `main.py` and a test helper, and `main` names a module and several functions. |
| 8 | Harness mixed with rules | Yes | `orchestrator.py` holds the cap, the queue, the settle rule and the finish check, all beside `create_agent` and `InMemorySaver`. `main.py` holds the rate limit policy beside the provider setup. `settle` recomputes the amount the backend already knows as `top_up`. |

Other duplicated mechanisms I found, to fix under issue 2 and 5:

- Money is formatted three ways: `dollars()` in the backend, `money()` in the dashboard, and `f"${x:,.2f}"` in the agent.
- Config is loaded by `load_dotenv` and `os.getenv` in `agent/main.py`, and `UNDERCOVER_DB` is read separately in `backend/database.py`. Ports sit in `package.json`, `playwright.config.ts` and `vite.config.ts`.
- A backend error is read two ways: `response.json()["detail"]` in `call_backend`, and the raw `response.text` in `reply`.
- The dashboard's TypeScript types are written by hand and repeat the backend's models.

## Decisions to review

1. **Layout.** The agent becomes four layers. `agent/client.py` is the one backend client. `agent/domain/` holds the business rules as plain functions, with no model or web imports. `agent/harness/` holds the model and provider setup, the retries and the two agents. `agent/tools/` holds `claim.py` and `queue.py`. The rule for a tool: a tool lives in `agent/tools/<the agent that uses it>.py`, and it only calls the client, never another layer.
2. **A shared contract module.** Routes, the status and decision enums, and the limits are written once in `backend/contract.py`, which imports nothing else from `backend/`. The backend, the agent and the tests import it. The agent still reaches the backend only through HTTP, and it depends on a module that holds names, not logic. The alternative is a copy in the agent that can drift.
3. **Generated TypeScript.** The dashboard's types and routes are generated from the backend's OpenAPI schema with `openapi-typescript`, through a script (`npm run generate:api`, written as an `.mjs` file so it works on Windows). This adds one dev dependency. A check fails if the generated file is out of date. The alternative is to keep writing them twice, which the review asks us not to.
4. **Prompts stay served by the backend.** The dashboard shows them to handlers, so they have to come from somewhere both can read, and the agent should read exactly what handlers see. I will keep `get_instructions`, move the files to `backend/prompts/`, and say so in `TECH_STACK.md`. Tell me if you would rather the agent owns them.
5. **Business rules the backend owns are read, not copied.** `settle` today recomputes the unpaid amount. The claim in `get_claim` will carry `amount_due`, which the backend already computes as `top_up`, and the agent will pay that. The cap, the queue filter and the finish check have no backend owner, so they stay in `agent/domain/`.
6. **Tool names the model sees.** Python functions follow rule 15 and end in `_tool` (`get_claim_tool`), but each tool keeps its short name for the model (`get_claim`) through `@tool("get_claim")`. That way no function in the repo shares a name with a backend endpoint, and the model's view doesn't change.
7. **Checking the prompts still work.** I will compare a live run capped at five claims, after a reseed, with the run I did earlier today (CLM-1001 approve $420.00, CLM-1008 approve $2,240.00, CLM-1011 approve $1,150.00, CLM-1018 refer, CLM-1010 decline). I will not open `data/evals/` unless you tell me to. If you want the score against the handlers' decisions, say so and I will run it.
8. **Limits I will choose.** Ids and thread ids up to 64 characters, section and reason text up to 2,000, step content up to 20,000, a to-do item 200 characters and at most 100 items, a cap up to 1,000 and a payout up to $1,000,000. Say if any should differ.

## How the criteria are checked

Each phase leaves `npm run check` green with no threshold lowered and no rule turned off, and is committed before the next. Tests that cover a fix are written first and shown failing on the old code. The browser checks use a Playwright script, as in the last build, since the Playwright MCP server isn't connected here. Tests never call a model. Only the one live run in phase 5 does, after a reseed and capped at five claims.

## Phase 1: The backend, validated and with its queries in one place (issues 1 and 8)

Move every SQL statement out of the endpoints into `backend/repository.py`. Endpoints validate and call. Tighten every request model and path parameter with the limits above, using `Literal` or enums for allowed values.

- [ ] A written list of all 37 `execute`, `executemany` and `executescript` calls, each marked fixed string with `?` parameters. The list is in the report.
- [ ] `grep -n "execute" backend/main.py` finds nothing, and `backend/repository.py` is the only module that imports `sqlite3` apart from `database.py`.
- [ ] `backend/repository.py` has no import of FastAPI, and `backend/main.py` has no import of `sqlite3`
- [ ] New tests send hostile input to every endpoint with a path or body parameter: a quote and `OR '1'='1` in an id, a 5,000 character id, a negative and an oversized number, a number beyond 64 bits, a string where a number goes, a number where a string goes, a wrong enum value, a 1 MB body text and `NaN`. Each is rejected with a 4xx or harmless, and none returns a 500
- [ ] Those tests fail on the old code (the 64-bit section number returns 500) and pass now
- [ ] After the hostile tests, `claims`, `decisions`, `payments` and `handlers` hold the same rows as before, which shows nothing was changed
- [ ] `/api/documents/manual/sections/99999999999999999999` returns 422, not 500
- [ ] The OpenAPI test passes, and every request model field has a type, an enum or a bound
- [ ] The existing backend behavior is unchanged: every existing backend and e2e test passes without edits to what they assert
- [ ] `npm run check` passes

## Phase 2: One definition of each route, status and limit (issue 5)

Add `backend/contract.py` with the routes (templates and functions), the status and decision enums, the limits and one money formatter. Add one configuration module per language that reads the backend URL and the database path from the environment with one default each. Generate the dashboard's types and routes from the OpenAPI schema.

- [ ] `grep -rn '"/api/\|`/api/' agent backend dashboard/src e2e` finds only `backend/contract.py` and the generated dashboard file
- [ ] `grep -rn "localhost\|127.0.0.1" agent backend dashboard/src` finds only the configuration modules, and the ports in `package.json`, `playwright.config.ts` and `vite.config.ts` come from one place each
- [ ] The status and decision names are an enum in Python and a generated union in TypeScript, and a grep for the quoted names finds only those and the tests that check them
- [ ] `npm run generate:api` rewrites the dashboard's generated file, and a check fails when it differs from what the backend would generate
- [ ] A test changes a route in `contract.py` and shows the backend, the agent client and the tests move together, and a renamed route that is missed fails the OpenAPI check
- [ ] Money is formatted by one function in Python and one in TypeScript, and the agent's output lines use the Python one
- [ ] `docs/TECH_STACK.md` says where the contract and the generated client live
- [ ] `npm run check` passes

## Phase 3: The agent in layers (issues 2, 3, 4 and 8)

Split `agent/main.py` and `agent/orchestrator.py` into `client.py`, `config.py`, `domain/`, `harness/` and `tools/`, as in the decisions above, with dependencies passed in.

- [ ] `agent/client.py` is the only module that imports `httpx`, with one timeout, one error type and one way to read a failure. The tools turn that error into text in one function
- [ ] `grep -rn "request(\|call_backend\|reply(" agent` finds none of the old helpers
- [ ] `agent/domain/` imports no `langchain`, `openai`, `langgraph` or `httpx`. A test checks this by reading the imports
- [ ] The domain tests need no stub model and no backend: the queue filter, the cap, the failure line, the finish check and the amount due are plain functions with plain inputs
- [ ] `agent/harness/` and `agent/tools/` import from `domain/` and `client.py`, and nothing in `domain/` imports them. A test builds the import graph for `agent/` and `backend/` and fails on any cycle or any import against the layer order
- [ ] No module imports another module's internals: `grep -rn "from agent import main\|import main" agent` finds nothing
- [ ] Every `@tool` is under `agent/tools/`, in `claim.py` or `queue.py`, and a test lists them. The queue tools take a run state object that is passed in, not a closure
- [ ] The orchestrator is built from a model, a client and a claim worker that are passed in. Its tests pass a fake worker and a fake client and patch nothing in another module
- [ ] `settle` pays `amount_due` from the backend, and the agent no longer computes the unpaid amount. A backend test covers `amount_due` for a new claim, a part paid claim and a rerun
- [ ] The existing stub model tests all still pass, rewritten only where an import moved
- [ ] The Ctrl-C, 429, 402 and unreachable provider behaviors are unchanged, shown by the existing tests
- [ ] `npm run check` passes

## Phase 4: Names that say what they are (issue 7)

Pick one convention, write it in `docs/CODE_STANDARDS.md`, and rename across the repo.

- [ ] A written list of every function name that appears more than once, and every vague name, in the report
- [ ] The convention is in `CODE_STANDARDS.md`: tools end in `_tool`, harness steps say what they run (`run_claim_agent_with_retries`), business rules are verbs on what they decide (`claim_is_in_queue`), and a repository function says what it reads or writes
- [ ] `work_claim` no longer names two things. The tool is `work_claim_tool` (shown to the model as `work_claim`), and the function behind it has its own name
- [ ] A test fails when two functions in `agent/` and `backend/` share a name, apart from the test helpers it lists
- [ ] The tools keep their model facing names, so the stub tests that call them by name still pass
- [ ] `grep` finds no old name in code, tests, prompts, the dashboard or `docs/`
- [ ] `npm run check` passes

## Phase 5: Prompts as goals and rules (issue 6)

Rewrite the two instruction files as a role, a goal, what a good result is, the rules and what the agent must not do, with no tool names and no numbered steps. Describe each tool by its own description.

- [ ] The tool descriptions in `agent/tools/` say what each tool is for, and a test fails if a prompt names a tool or any other identifier from the code
- [ ] A test fails if a prompt holds a numbered step list, apart from a list of business rules
- [ ] The rules that remain are the business rules: decide only from sections you read, the three decisions and what each means, the payout method, the sign-off limit and that the agent can't sign off, the feedback rules, and what the final line says
- [ ] I list every other prompt in the repo, including the stub prompts in tests and the user message the orchestrator is given, and fix any that name a tool or script a step
- [ ] Renaming a tool no longer touches a prompt, shown by renaming one in a test
- [ ] Live, after a reseed with `npm run dev` running: `uv run -m agent --limit 5` finishes by itself, and I compare each claim's decision and payout with today's earlier run and report every difference
- [ ] Live: every approval over $1,000 is waiting for sign-off with no payment, and every other approval is paid exactly its payout
- [ ] The report says whether serving the prompts from the backend is justified, with the reason
- [ ] `npm run check` passes

## Phase 6: The dashboard, the documents and the report (issues 1 to 8, across the repo)

Look for the same patterns in `dashboard/` and `e2e/`, bring the documents in line and write the report.

- [ ] The dashboard has no logic that belongs in the backend (such as a payout rule) mixed with its fetching, and I list what I looked for
- [ ] `e2e/` and every test use the route and status definitions, not string copies
- [ ] `docs/CODE_STANDARDS.md`, `docs/STATUS.md` and `docs/TECH_STACK.md` describe the new structure, the layer order, where a tool goes and the naming convention
- [ ] `docs/STATUS.md` records the live run from phase 5
- [ ] The report lists, for each issue: what I verified, every instance found, what I changed, and what I left alone and why
- [ ] `npm run check` passes, with no threshold lowered, no rule turned off and no file excluded, and I report the results

## Not in this plan

- Scoring against `data/evals/`, unless you ask.
- New features. Behavior stays as it is, apart from the 500 that becomes a 422 and the limits on input.
- Changes to the rules in `docs/SPEC.md`.
- Sign-in, other roles on the API and rate limiting by caller, which the spec leaves out.
