"""The improver: an agent that improves the claim agent, one round at a time.

As in labs/week2day5.ipynb, it is a LangChain agent whose instructions wrap a
recipe: read the results, propose a change, run the evaluations, then improve the
recipe. HumanInTheLoopMiddleware pauses it before either propose tool runs, until
a handler approves or rejects the proposal on the dashboard; its progress is saved
on a thread of the round's own, so a round waiting for a handler survives a
restart. Code does the rest: the first evaluations a version needs, the trial's
three evaluations through the dispatcher, and the verdict, which the backend
applies by the rule.

A round's work is done in stretches: from its start, or a handler's decision, to
the next pause or the end. The agent's service holds its one-run lock for each.
"""

import contextlib
import contextvars
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    HumanInTheLoopMiddleware,
    InterruptOnConfig,
    ModelCallLimitMiddleware,
    ModelRequest,
    ModelResponse,
    after_model,
    wrap_model_call,
)
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.runtime import Runtime
from langgraph.types import Command

from agent import api, checkpoints, dispatcher, improver_api, provider, tracing
from agent.tools import APPROVED_BY_A_HANDLER, IMPROVER_TOOLS, ImproverContext

START = "Please carry out one round of your recipe."
MAX_MODEL_CALLS = 30
TRIAL = ("evaluation", "held_out", "held_out")
"""A new version's evaluations: once on the evaluation set, twice on the held-out."""
NO_VERSION = "There's no new version to evaluate. Propose a change first."


@wrap_model_call
def one_proposal_at_a_time(request: ModelRequest, handler) -> ModelResponse:
    """Turn off parallel tool calls, so a reply never holds two proposals."""
    settings = {**request.model_settings, "parallel_tool_calls": False}
    return handler(request.override(model_settings=settings))


@after_model
def record_usage(state: AgentState, runtime: Runtime[ImproverContext]) -> None:
    """Record each of the improver's replies' tokens and cost with its round.

    The backend refuses a stopped round's, which ends the improver's work.
    """
    reply = state["messages"][-1]
    if not isinstance(reply, AIMessage):
        return
    usage = reply.usage_metadata or {}
    cost = (reply.response_metadata.get("token_usage") or {}).get("cost") or 0.0
    improver_api.record_improver_call(
        runtime.context.round_id,
        {
            "model": reply.response_metadata.get("model_name") or "improver",
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
            "cost": float(cost),
        },
    )


def build_improver(instructions: str, llm=None):
    """Build the improver with its instructions, around its round's recipe."""
    approval: dict[str, bool | InterruptOnConfig] = {
        name: InterruptOnConfig(allowed_decisions=["approve", "reject"])
        for name in APPROVED_BY_A_HANDLER
    }
    # After-model hooks run last first, so each reply's usage is recorded before
    # the improver pauses on a proposal
    middleware: list[AgentMiddleware[Any, Any, Any]] = [
        one_proposal_at_a_time,
        ModelCallLimitMiddleware(thread_limit=MAX_MODEL_CALLS),
        HumanInTheLoopMiddleware(interrupt_on=approval),
        record_usage,
    ]
    return create_agent(
        model=llm or provider.improver_model(),
        tools=IMPROVER_TOOLS,
        system_prompt=instructions,
        middleware=middleware,
        context_schema=ImproverContext,
        checkpointer=checkpoints.saver(),
    )


def run_evaluation(labelled_set: str, version: int, round_dict: dict[str, Any]) -> None:
    """Run one of the round's evaluations through the dispatcher.

    It runs in a fresh context, since a graph compiled without a checkpointer
    otherwise saves into the improver's thread, which called it.
    """
    contextvars.Context().run(
        dispatcher.run_evaluation,
        labelled_set,
        False,
        round_dict["settings"]["improver_concurrency"],
        version,
        round_dict["round_id"],
    )


def first_evaluations(round_dict: dict[str, Any]) -> None:
    """Run the evaluations the version a round starts from still needs."""
    needed = dict(round_dict["evaluations_needed"])
    for progress, labelled_set in enumerate(TRIAL, start=1):
        if needed[labelled_set] == 0:
            continue
        needed[labelled_set] -= 1
        improver_api.record_round_stage(
            round_dict["round_id"], "first_evaluations", progress
        )
        run_evaluation(labelled_set, round_dict["base_version"], round_dict)


def run_trial(round_id: int) -> str:
    """Evaluate the round's new version on both sets, then have the backend decide.

    An evaluation the round can't afford is refused, and the version is rolled back.
    """
    round_dict = improver_api.get_round(round_id)
    version = round_dict["version_tried"]
    if version is None or round_dict["verdict"] is not None:
        return NO_VERSION
    refused = ""
    for progress, labelled_set in enumerate(TRIAL, start=1):
        improver_api.record_round_stage(round_id, "evaluating", progress)
        try:
            run_evaluation(labelled_set, version, round_dict)
        except api.BackendError as error:
            refused = f"{error}. "
            break
    decided = improver_api.decide_round_verdict(round_id)
    verdict = "Kept" if decided["verdict"] == "kept" else "Rolled back"
    current = version if decided["verdict"] == "kept" else decided["base_version"]
    scores = {
        "held_out_before": decided["held_out_before"],
        "held_out_after": decided["held_out_after"],
    }
    return (
        f"{refused}{verdict} version {version}: {decided['why']}. Version {current} is"
        f" now the current version.\n{scores}"
    )


def pending_proposal(result: dict[str, Any]) -> dict[str, Any] | None:
    """The tool call the improver is paused on, if it is paused."""
    interrupts = result.get("__interrupt__")
    if not interrupts:
        return None
    return interrupts[0].value["action_requests"][0]


def record(round_id: int, request: dict[str, Any]) -> dict[str, Any]:
    """Record the proposal the improver is paused on, for a handler to decide."""
    if request["name"] == "propose_change":
        return improver_api.record_change_proposal(round_id, request["args"])
    return improver_api.record_recipe_proposal(round_id, request["args"])


def work(round_dict: dict[str, Any], payload: Any, llm=None) -> None:
    """Run the improver until it pauses for a handler or ends its round.

    A proposal outside the models allowed goes straight back to the improver with
    the reason, without reaching a handler.
    """
    round_id = round_dict["round_id"]
    improver = build_improver(improver_api.get_improver_instructions(round_id), llm)
    config: RunnableConfig = {
        "configurable": {"thread_id": round_dict["thread_id"]},
        **tracing.improver_trace_config(round_id, round_dict["started_at"]),
    }
    context = ImproverContext(round_id, run_trial)
    while True:
        result = improver.invoke(payload, config, context=context, durability="sync")
        request = pending_proposal(result)
        if request is None:
            improver_api.finish_round(round_id)
            return
        proposal = record(round_id, request)
        if proposal["status"] != "refused":
            return
        payload = rejection(proposal["message"])


def rejection(message: str) -> Command:
    return Command(resume={"decisions": [{"type": "reject", "message": message}]})


def in_a_stretch(round_id: int, stretch) -> None:
    """Do a stretch of a round's work; stop the round if the improver can't go on.

    A round the backend has already stopped or finished is left as it is.
    """
    try:
        stretch()
    except Exception as error:
        # The round may already be stopped or finished, which the backend refuses
        with contextlib.suppress(api.BackendError):
            improver_api.fail_round(round_id, str(error)[:1000] or type(error).__name__)
        raise


def run_round(started_by: str, llm=None) -> int:
    """Start a round: its first evaluations, then the improver up to its first pause."""
    round_dict = improver_api.create_round(started_by)
    round_id = round_dict["round_id"]

    def stretch() -> None:
        first_evaluations(round_dict)
        improver_api.record_round_stage(round_id, "improving", 0)
        work(round_dict, {"messages": [HumanMessage(START)]}, llm)

    in_a_stretch(round_id, stretch)
    return round_id


def resume_round(
    proposal_id: int, decision: str, message: str, handler: str, llm=None
) -> int:
    """Record a handler's decision on a proposal, then carry the round on."""
    proposal = improver_api.record_proposal_decision(
        proposal_id, decision, message, handler
    )
    round_id = proposal["round_id"]
    answer: dict[str, str] = {"type": "approve"}
    if decision == "reject":
        answer = {"type": "reject", "message": message}
    round_dict = improver_api.get_round(round_id)
    payload = Command(resume={"decisions": [answer]})
    in_a_stretch(round_id, lambda: work(round_dict, payload, llm))
    return round_id


def drop_round(round_id: int) -> None:
    """Drop the saved work of a round a handler stopped."""
    thread_id = improver_api.get_round(round_id)["thread_id"]
    checkpoints.saver().delete_thread(thread_id)
