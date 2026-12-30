# Process

`uv sync` and `npm install` at the repo root install everything, including a git pre-commit hook. `npm run dev` starts the backend, the dashboard and the agent service (each reloading on changes), passing them `.env`, so with `DATABASE_URL` set they use Supabase. `npm run seed` rebuilds the database `.env` names.

`npm run check` runs every check:

- Python: ruff (lint and format), pyright, and pytest with 80% coverage
- TypeScript: ESLint, Prettier, tsc, and vitest with 80% coverage
- Playwright end-to-end tests

The pre-commit hook runs the format, lint, type and unit test checks on every commit.

The checks prove the code works. They don't prove it is well built: a pilot passed every check while one module grew to hold the model, the backend client and the harness, with two ways to call the backend. So every change is also reviewed against `docs/CODE_STANDARDS.md`, as below.

## Planning

When asked to plan, as in "Please plan the pilot", write the plan to `docs/PLAN.md` and write no code.

- Split the work into phases, usually 5 or 6, each building on the last.
- Include a **Code structure** section: the modules each phase adds or changes, and the one job each module does. If a phase would give a module a second job, the plan splits it first. Name the functions and tools that are new, following the naming rules.
- Describe the agent's instructions by their goal and their rules, never as a list of steps.
- Give each phase detailed success criteria that you can verify yourself: tests that pass, commands and their output, API calls and their responses, and pages you check in the browser with the Playwright MCP server. Include the review below as a criterion of every phase. Write each one as a checkbox.
- Then stop and wait until you are asked to implement the plan.

## Implementing

When asked to implement the plan, as in "Please implement the plan for the pilot", build every phase in order without stopping. For each phase:

1. Build it, with tests.
2. Check every success criterion and fix whatever fails.
3. Review the phase's diff (`git diff`) against the review checklist below, and fix what it finds.
4. Tick off its criteria in `docs/PLAN.md` and update `docs/STATUS.md`.
5. Commit. The pre-commit hook runs the checks; if it fails, fix the problem and commit again.

When the last phase is done, review the whole build's diff against the checklist once more, run `npm run check`, and report both.

## The review checklist

Read the diff as a reviewer would, and fix every "no":

- Is every call to the backend made through `agent/api.py` or `dashboard/src/api.ts`? A search for `http`, `localhost` and `/api/` outside those files and the config finds nothing new.
- Does each module still do one job? Does any module import another's helpers or reach into it?
- Is there one way to do each thing, with no copied helper?
- Do the tools share state through the runtime context, all in `agent/tools.py`?
- Does every new API input have a pattern, range or maximum length, and does every new body refuse unknown fields?
- Do the names say what each thing is, with no tool and function sharing a name?
- Do the agent's instructions give it a goal and rules rather than steps?
- Did we write something the framework already has?

`agent/tests/test_structure.py` checks some of these automatically, such as only `agent/api.py` calling the backend. A check like this is added whenever a review finds a mistake that a test could catch.

## Rules

- Add tests with each change. Tests never call a model; use a stub model.
- Outside a plan, review and then commit each change once you have checked it.
- Run `npm run check` before you hand work over.
- Never use `git commit --no-verify`.
- Never lower a threshold, turn off a rule or exclude a file to get a green run. If a rule looks wrong, stop and ask.
- Keep `docs/STATUS.md` up to date.
- Never push.
- Don't open `data/evals/` unless you're asked to.
- Everything must work on Windows: write `package.json` scripts as `uv run` commands or `.mjs` files.
- For live runs with the real model, reseed once first (`npm run seed`), then keep to the runs a brief asks for: dispatches, evaluations and the improver's rounds started on the dashboard. Browser checks sign in as a handler with `HANDLER_PASSWORD` from `.env`. To try one claim, `uv run -m agent CLM-1001`. To keep the main database as it is, run a backend without `.env` on a scratch SQLite database (`UNDERCOVER_DB`) and point the agent at it with `UNDERCOVER_API`.
- `npm run check` needs no Supabase, Langfuse or OpenRouter, and never reads `.env`: the tests run on SQLite with a stub model, a stub judge and an in-memory checkpointer, and sign tokens with a key of their own. Playwright starts stand-ins for the agent service (port 8003, recording the dispatches, evaluations, rounds and decisions it is asked to start), the judge (8004) and Supabase Auth (8005), and a setup project signs in once.
