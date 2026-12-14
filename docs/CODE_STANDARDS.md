# Code standards

The code is moving from pilot to production grade. These standards apply to all new and changed code, and to code you touch.

## General

1. Keep it simple, do not overcomplicate.
2. Comments only when necessary.
3. Be concise: a short README and no emojis.
4. IMPORTANT: avoid overly defensive code. Handle exceptions only when necessary.
5. Use uv: ALWAYS `uv run`, NEVER `python3`.
6. TypeScript: strict mode, never `any`.

## Production grade

7. **Security.** Never build SQL from request data: use `?` parameters only. Validate every input at the edge, with types, allowed values (`Literal` or enums), lengths and ranges. Keep secrets out of code, logs and prompts.
8. **Layers.** Endpoints validate and call; they do not run SQL. Queries live in a data-access module. Business rules are plain functions with no model, web or framework imports.
9. **Harness and business logic are separate.** Code that builds agents, models, retries and streaming never holds business rules, and rules never import the harness.
10. **One way to do each thing.** One backend client with one error type and one timeout. If two modules do the same job in different ways, merge them.
11. **Loose coupling.** Modules depend on small, stable interfaces, never on another module's internals (no `from agent import main` to reach its functions). Pass dependencies in instead of importing them. No import cycles. Shared code goes in its own module.
12. **No ad hoc literals.** Routes, base URLs, ports, statuses, decisions, model names, timeouts and limits are defined once, as constants, enums or functions, and used everywhere, including tests. Configuration comes from the environment, with one default.
13. **One place for tools.** Every agent tool lives under one package, grouped by who uses it. Say where a tool goes and follow that.
14. **Prompts give goals, not scripts.** Tell the agent its role, goal, rules and limits, and let it choose its tools. Don't name tools or number steps in a prompt unless a step is a business rule.
15. **Naming.** A name says what a thing does, and shows whether it is a tool, a harness step or a business rule. No two functions in the repo share a name, and names don't repeat a module's name. Tools end in `_tool` or live in the tools package, and the choice is applied everywhere.
16. **Tests.** Cover hostile input, error paths and the boundaries between layers, not only the happy path.
