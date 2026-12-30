"""The claim agent as a LangGraph graph: its state, nodes and edges.

The agent node and the tools node go back and forth, as in create_agent, until
the model stops asking for tools. Then the graph reads the decision from the
backend: a payout the backend holds waits for a handler's sign-off with
interrupt(), and an approval is paid in a node of its own, so a step that runs
again after a restart never pays twice. The graph never applies the limit
itself. Every message, tool call and tool result is recorded on the claim.
"""

import json
from collections.abc import Callable
from typing import Annotated, Any, NotRequired, TypedDict, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest, ToolInvocationError
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from agent import api
from agent.tools import CLAIM_TOOLS, ClaimContext

MAX_MODEL_CALLS = 30


class ClaimState(TypedDict):
    """What the graph keeps for one claim, saved after every step."""

    messages: Annotated[list[AnyMessage], add_messages]
    model_calls: int
    payout: NotRequired[float]
    to_pay: NotRequired[float]
    held: NotRequired[bool]
    signed_off_by: NotRequired[str]


def steps(message: AnyMessage) -> list[tuple[str, str]]:
    """Turn one message from the agent's work into steps for the dashboard."""
    if isinstance(message, ToolMessage):
        return [("tool_result", f"{message.name}: {message.text}")]
    found = []
    if message.text:
        found.append(("message", message.text))
    if isinstance(message, AIMessage):
        for call in message.tool_calls:
            args = ", ".join(f"{k}={json.dumps(v)}" for k, v in call["args"].items())
            found.append(("tool_call", f"{call['name']}({args})"))
    return found


def record(claim_id: str, message: AnyMessage) -> None:
    for kind, content in steps(message):
        api.record_step(claim_id, kind, content)


def record_usage(context: ClaimContext, reply: AIMessage, model_name: str) -> None:
    """Record a model reply's tokens and cost, as OpenRouter reports them."""
    usage = reply.usage_metadata or {}
    cost = (reply.response_metadata.get("token_usage") or {}).get("cost") or 0.0
    api.record_model_call(
        context.claim_id,
        {
            "run_id": context.run_id,
            "model": reply.response_metadata.get("model_name") or model_name,
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
            "cost": float(cost),
        },
    )


def report_refusal(error: api.BackendError | ToolInvocationError) -> str:
    """Give the model the backend's reason, or the tool's, when a tool call fails."""
    if isinstance(error, api.BackendError):
        return f"Refused with status {error}"
    return error.message


def record_tool_result(
    request: ToolCallRequest,
    execute: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
) -> ToolMessage | Command[Any]:
    """Run one tool call and record its result on the claim."""
    result = execute(request)
    if isinstance(result, ToolMessage):
        context = cast(ClaimContext, request.runtime.context)
        record(context.claim_id, result)
    return result


def build_claim_graph(
    llm: BaseChatModel, instructions: str, checkpointer: BaseCheckpointSaver
):
    """Build the claim graph with its tools, saving progress in the checkpointer."""
    model = llm.bind_tools(CLAIM_TOOLS)
    model_name = getattr(llm, "model_name", None) or type(llm).__name__
    system = SystemMessage(instructions)

    def agent(state: ClaimState, runtime: Runtime[ClaimContext]):
        """Call the model with the conversation so far, and record its reply."""
        reply = model.invoke([system, *state["messages"]])
        if isinstance(reply, AIMessage):
            record_usage(runtime.context, reply, model_name)
        record(runtime.context.claim_id, reply)
        return {"messages": [reply], "model_calls": state["model_calls"] + 1}

    def read_decision(state: ClaimState, runtime: Runtime[ClaimContext]):
        """Read the decision from the backend: what is left to pay, and if it's held."""
        claim_id = runtime.context.claim_id
        claim = api.get_claim(claim_id)
        decision = claim["decision"]
        if decision is None or decision["decision"] != "approve":
            return {"to_pay": 0.0, "held": False}
        held = claim["status"] == "waiting_for_sign_off"
        to_pay = 0.0
        if claim["payment"] is None:
            to_pay = round(decision["payout"] - claim["amount_paid"], 2)
        if held:
            api.record_step(
                claim_id, "message", "Waiting for a handler's sign-off on the payout"
            )
        return {"payout": decision["payout"], "to_pay": to_pay, "held": held}

    def wait_for_sign_off(state: ClaimState, runtime: Runtime[ClaimContext]):
        """Wait for a handler to sign off a payout the backend holds."""
        answer = interrupt(
            {"claim_id": runtime.context.claim_id, "payout": state.get("payout")}
        )
        return {"signed_off_by": answer["handler"]}

    def pay(state: ClaimState, runtime: Runtime[ClaimContext]):
        """Pay what is left to pay; the backend treats a repeat as done."""
        claim_id = runtime.context.claim_id
        claim = api.pay_claim(claim_id, state.get("to_pay", 0.0))
        payment = claim["payment"]
        line = f"Paid ${payment['amount']:,.2f}"
        if payment["signed_off_by"]:
            line += f", signed off by {payment['signed_off_by']}"
        api.record_step(claim_id, "message", line)
        return {}

    builder = StateGraph(ClaimState, context_schema=ClaimContext)
    builder.add_node("agent", agent)
    builder.add_node(
        "tools",
        ToolNode(
            CLAIM_TOOLS,
            handle_tool_errors=report_refusal,
            wrap_tool_call=record_tool_result,
        ),
    )
    builder.add_node("read_decision", read_decision)
    builder.add_node("wait_for_sign_off", wait_for_sign_off)
    builder.add_node("pay", pay)

    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", after_agent, ["tools", "read_decision", END])
    builder.add_edge("tools", "agent")
    builder.add_conditional_edges(
        "read_decision", after_decision, ["wait_for_sign_off", "pay", END]
    )
    builder.add_edge("wait_for_sign_off", "pay")
    builder.add_edge("pay", END)
    return builder.compile(checkpointer=checkpointer)


def after_agent(state: ClaimState) -> str:
    """Run the tools the model asked for, unless its calls are used up, then decide."""
    last = state["messages"][-1]
    if isinstance(last, AIMessage) and last.tool_calls:
        return END if state["model_calls"] >= MAX_MODEL_CALLS else "tools"
    return "read_decision"


def after_decision(state: ClaimState) -> str:
    """Wait for a sign-off on a held payout, pay an approval, or finish."""
    if state.get("held"):
        return "wait_for_sign_off"
    if state.get("to_pay", 0) > 0:
        return "pay"
    return END
