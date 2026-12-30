# Code standards

1. Keep it simple, do not overcomplicate.
2. Comments only when necessary.
3. Be concise: a short README and no emojis.
4. IMPORTANT: avoid overly defensive code. Handle exceptions only when necessary. Validating input at the API boundary (rule 11) is required, not defensive.
5. Use uv: ALWAYS `uv run`, NEVER `python3`.
6. TypeScript: strict mode, never `any`.

Simple means easy to read and change, not the fewest lines today. Code that passes every test can still fail review: these rules are checked by reading the diff, as `docs/PROCESS.md` says.

## Structure

7. **One module, one job.** A module that gathers a second job is split before it grows further: the backend's routes are in a router for each job (`main.py` for claims, `runs.py`, `rounds.py`, `configuration.py`, `settings_routes.py`, `auth.py`). Never import another module's private helpers, never reach into a module to borrow something it uses internally, and no import cycles.
8. **One way to call each service, with its address in one place.** Every call from the agent to the backend goes through `agent/api.py`, which holds the base URL (`UNDERCOVER_API`) and one function per operation. Every call from the backend to the agent service goes through `backend/agent_client.py` (`UNDERCOVER_AGENT`). The improver's calls go through `agent/improver_api.py`, which uses `agent/api.py`'s `call`, so the address stays in one place and the claim agent's client has no way to scores or the handlers' decisions. Every call from the dashboard goes through `dashboard/src/api.ts`, and its sign-in through `dashboard/src/auth.ts`, the only Supabase client. The judge is called only from `backend/judge.py`. No URL, host or port appears anywhere else, outside configuration such as `vite.config.ts` and `playwright.config.ts`. The e2e tests share one helper in `e2e/api.ts`.
9. **The agent's layers stay apart:**
   - `agent/api.py`: the backend client
   - `agent/provider.py`: which model, where it runs
   - `agent/tools.py`: every tool, and the context the tools of each agent share
   - `agent/graph.py`: the claim agent as a LangGraph graph, its state, nodes and edges, which take the place of the claim agent's middleware
   - `agent/checkpoints.py`: where the graph saves its progress
   - `agent/tracing.py`: tracing in Langfuse
   - `agent/harness.py`: running the claim graph on one claim, the one place the dispatcher touches the claim agent
   - `agent/dispatcher.py`: the dispatcher, a graph with no model that works a dispatch or an evaluation with up to N claim agents at once
   - `agent/claims.py`: UnderCover's rules that the harness and tools apply
   - `agent/improver.py`: the improver, an agent that improves the claim agent's configuration a round at a time
   - `agent/improver_api.py`: the improver's backend client
   - `agent/service.py`: the agent's web service, its entry point for the backend

   Tools share state through LangChain's runtime context (`create_agent(..., context_schema=...)` and a `runtime: ToolRuntime[...]` argument), never through closures or module globals. A tool that acts on one claim takes the claim from its context, not from the model.
10. **Use the framework first.** Before writing harness machinery, check whether LangChain, LangGraph or FastAPI already has it, such as `ToolNode`'s error handling for tool errors, a runtime context for shared state, `Send` and `max_concurrency` for working claims in parallel, or a node's `RetryPolicy` and `error_handler` for retries.

## The API

11. **Validate every input at the boundary.** Every id in a path has a pattern, every number its range, every string a maximum length, and every amount must be finite. Request bodies refuse unknown fields. SQL is always parameterized, never built from strings. Error responses never echo the request's input back.

## Naming

12. **A name says what a thing is.** A tool is named for what it does for the model, after its backend operation where there is one. A harness function says what it runs, such as `run_claim` or `run_dispatch`. A tool and a function never share a name.

## Instructions for agents

13. **Give an agent a goal, not a script.** The improver's recipe is data it follows, and may be a list of steps; the instructions around it give the goal and rules. Instructions say what the agent is for, what a good result looks like, the rules it must follow and what the system enforces. They don't list steps or the order in which to call tools: if the work is a fixed sequence, write it as code. Rules that must hold, such as a sign-off, are enforced in code, and the instructions only explain them. A fixed rule that needs no judgment, such as which claim a dispatch works next, is code with no model at all.
