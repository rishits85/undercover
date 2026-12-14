# Human review

## Message to the agent

The code is now evolving from pilot to production grade. Everything you write or change from here on must meet production standards, as set out in `docs/CODE_STANDARDS.md` and `docs/PROCESS.md`. "It works" is no longer enough: the code must be secure, consistent, loosely coupled and easy to read and change.

A human reviewer has read the agent code (`agent/`) and the backend (`backend/`) and raised the issues below. For each issue:

1. **Verify it.** Follow the verification steps and write down what you found. If an issue is not real, or only partly real, say so and show the evidence. Do not "fix" something that is not broken.
2. **Find similar problems in the whole repo.** The reviewer saw one example. Search `agent/`, `backend/`, `dashboard/`, `e2e/` and the tests for the same pattern, and list every instance.
3. **Fix them all**, with tests, following the standards.
4. **Report.** For each issue, say what you verified, the instances you found, what you changed and what you left alone and why.

Write a short plan in `docs/PLAN_REVIEW.md` first (phases, with checkable success criteria, as in `docs/PROCESS.md`) and stop for the student's review before you change code.

## Issues

### 1. Database queries run straight from API endpoints, with no sanitation

Endpoints in `backend/main.py` call `db.execute(...)` directly with values from the request. This could be a security threat.

Verify:
- List every `execute`, `executemany` and `executescript` call in `backend/`. For each, say whether the SQL is a fixed string with `?` parameters, or is built with an f-string, `.format`, `%` or `+` from request data.
- Check what each endpoint validates before the query: path and body types, allowed values (use `Literal` or enums), lengths and ranges. Note any endpoint that accepts a free string or number without limits.
- Try hostile input against the running backend, such as a claim id of `CLM-1001' OR '1'='1`, a very long string, a negative number and a wrong type, and record the responses.

Fix and look for similar:
- Never build SQL from request data. Parameters only.
- Move queries out of the endpoint functions into a data-access layer (such as `backend/repository.py`), so endpoints validate and call, and only the repository touches SQL.
- Validate every input in the request models: types, allowed values, lengths and ranges.
- Add tests that send hostile input and check it is rejected or harmless.

### 2. Two different ways of calling the backend

The agent calls the backend through `call_backend` in `agent/main.py`, which raises on errors, and through `request` and `reply` in `agent/tools.py`, which hand errors back as text.

Verify:
- List every place in `agent/` that makes an HTTP call, and which of the two ways it uses.
- Note the differences: error handling, timeouts, what is returned.

Fix and look for similar:
- One backend client module, with one way to call, one timeout and one error type. The tools may turn a failure into text for the model; that conversion belongs in one place, built on the same client.
- Look for any other duplicated mechanisms in the repo (two ways to load config, two ways to format money, two ways to parse a response) and merge them.

### 3. The orchestrator reaches into `main` and is tightly coupled to it

`agent/orchestrator.py` does `from agent import main` and calls `call_backend`, `describe`, `BackendError` and `StopBatch` from it, so the two modules depend on each other's internals.

Verify:
- List every name `orchestrator.py` takes from `main.py`, and every name the other modules take from each other. Draw the import graph and check for cycles and for modules importing things they should not know about.
- Check whether the tests have to patch `main` to test the orchestrator.

Fix and look for similar:
- Shared pieces (the backend client, error types, provider and model setup) go in their own modules that both depend on. Modules depend on small, stable interfaces, never on another module's internals.
- Pass dependencies in (the model, the client, the claim worker) instead of importing and calling them from another module.
- Check the whole repo, including `backend/` and the tests, for the same coupling.

### 4. Some tools live in the orchestrator and some in `tools.py`

`agent/tools.py` holds the claim agent's tools, while the orchestrator builds its own tools inside `make_tools` in `agent/orchestrator.py`.

Verify:
- List every function decorated with `@tool` or passed to an agent as a tool, and where it is defined.

Fix and look for similar:
- One place for tools, organised by who uses them, for example `agent/tools/claim.py` and `agent/tools/queue.py`, with one rule for where a tool goes. A tool that needs run state takes it through a small object, not a closure over module internals.
- Check for other things that are split across places without a rule (prompts, constants, helpers).

### 5. API calls use ad hoc string literals instead of constants

Paths such as `"/api/claims"`, `f"/api/claims/{claim_id}/start"` and `"/api/instructions"` are written out where they are used, in the agent, the dashboard, the tests and the backend itself. `BACKEND_URL` is also hard-coded.

Verify:
- Search the whole repo for `"/api/`, `'/api/`, `localhost` and `http://` and list every hit with its file.

Fix and look for similar:
- Define each route once, as a constant or a function (such as `claim_start(claim_id)`), in one module per language, and use it everywhere. Read base URLs and ports from configuration or the environment, with one default.
- Do the same for other repeated literals: status names, decision names, provider URLs, model names, timeouts and limits. Use enums or constants.
- Keep the backend routes, the agent client and the dashboard in step. Prefer generating the TypeScript client and types from the backend's OpenAPI schema over writing them twice.

### 6. The system prompt is a script, not a goal

`backend/instructions_claim.md` and `backend/instructions_queue.md` tell the agent each step to take and which tool to call (for example "Read the claim with `get_claim`"). The agent should be given a goal, the rules and the constraints, and work out for itself which tools to use. Tool names in the prompt also tie the prompt to the code.

Verify:
- List every tool name and every numbered step in both instruction files.
- Check what happens when a tool is renamed: does the prompt silently go stale?

Fix and look for similar:
- Rewrite the instructions as: the role, the goal, what a good result is, the rules (the decisions and what each means, the payout method, the limits) and what the agent must not do. Describe tools by what they are for, through their own descriptions, not by name in the prompt.
- Keep only the steps that are real business rules (such as "decide only from sections you have read"), and say them as rules.
- Check every other prompt in the repo, including the tests' stub prompts and any text sent to a model, for the same problem. Run the evals or a live run afterwards to show the agent still decides correctly, and report any change in results.
- Serving the prompts through the backend's API is a design choice to question: say whether it is justified or whether the prompts belong with the agent.

### 7. Confusing method names

`work_claim` exists in `agent/main.py` and again as a tool inside the orchestrator, with different meanings. The name does not say whether it is a tool, an orchestrator step or a helper, or where it lives.

Verify:
- List every function name that appears more than once in the repo, and every name that does not say what it does or what layer it belongs to.

Fix and look for similar:
- A name says what the thing does, and where it needs to, what kind of thing it is. For example, the tool the orchestrator calls could be `work_claim_tool`, and the function behind it `run_claim_agent_with_retries`. Pick one convention and write it in `docs/CODE_STANDARDS.md`.
- Rename across the repo, including tests and docs, and check nothing else refers to the old names, such as prompts or the dashboard.

### 8. The agent harness and the business logic are mixed together

The harness (building the agent, the model and provider, retries, streaming steps, the run loop) is in the same modules as business logic (settling payments, deciding when a run can finish, the cap, what counts as in the queue).

Verify:
- For each module in `agent/`, say what is harness and what is business logic. Look for functions that do both, such as one that calls the model and applies a payment rule.

Fix and look for similar:
- Separate them. The business rules (queue, cap, settling, completion checks) live in plain functions with no model or framework imports and tests that need no stub model. The harness calls them. For example, `agent/harness/` for agents, models and retries, and `agent/domain/` for the rules.
- Business rules that the backend already owns should be called there, not copied into the agent.
- Check `backend/` and `dashboard/` for the same mix of logic and plumbing.

## Done when

- Each issue has a written finding, with evidence.
- Every similar instance found in the repo is fixed or listed with a reason.
- `docs/CODE_STANDARDS.md`, `docs/STATUS.md` and `docs/TECH_STACK.md` match the new structure.
- `npm run check` passes, with no threshold lowered and no rule turned off.
