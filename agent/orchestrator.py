"""The orchestrator: one run that works the whole queue with a claim agent per claim."""

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from agent import main
from agent.main import BackendError, StopBatch, call_backend, describe

IN_QUEUE = ("waiting", "failed")


class Todo(BaseModel):
    text: str
    status: Literal["to_do", "in_progress", "done", "left_for_handler"]


def claims_in_queue() -> list[dict]:
    """Return the claims a run may work: waiting ones and ones to try again."""
    return [c for c in call_backend("GET", "/api/claims") if c["status"] in IN_QUEUE]


def settle(claim_id: str) -> None:
    """Pay an approval within the limit that was decided but not paid."""
    claim = call_backend("GET", f"/api/claims/{claim_id}")
    decision = claim["decision"]
    if claim["status"] != "decided" or decision is None:
        return
    left = round(decision["payout"] - claim["amount_paid"], 2)
    if decision["decision"] == "approve" and left > 0:
        call_backend("POST", f"/api/claims/{claim_id}/payment", {"amount": left})


def outcome_line(claim_id: str, error: str | None) -> tuple[str, str]:
    """Say how a worked claim stands: its outcome and the line for the agent."""
    claim = call_backend("GET", f"/api/claims/{claim_id}")
    decision = claim["decision"]
    if claim["status"] in ("failed", "needs_handler") or decision is None:
        line = f"{claim_id}  failed: {claim['failure'] or error}"
        if claim["status"] == "needs_handler":
            line += " (failed twice, so it needs a handler)"
        return "failed", line
    line = f"{claim_id}  {decision['decision']}  ${decision['payout']:,.2f}"
    if claim["status"] == "waiting_for_sign_off":
        line += " (waiting for a handler's sign-off)"
    if error:
        line += f" (the agent then failed: {error})"
    return decision["decision"], line


def try_claim(claim_id: str) -> str | None:
    """Work a claim, returning the error if it failed; a batch-wide failure stops."""
    try:
        main.work_claim(claim_id)
    except StopBatch:
        raise
    except Exception as error:  # one bad claim shouldn't stop the run
        return describe(error)
    return None


@dataclass
class Run:
    """What the harness knows about one run of the queue, and its checks."""

    run_id: int
    cap: int
    started: list[str] = field(default_factory=list)
    outcomes: dict[str, str] = field(default_factory=dict)
    summary: str | None = None
    finished: bool = False

    def work(self, claim_id: str) -> str:
        """Work one claim with a new claim agent, within the cap, and report a line."""
        try:
            status = call_backend("GET", f"/api/claims/{claim_id}")["status"]
        except BackendError as error:
            return f"{claim_id} can't be worked: {error}"
        if status not in IN_QUEUE:
            return f"{claim_id} can't be worked: its state is {status}"
        if claim_id not in self.started:
            if self.cap and len(self.started) >= self.cap:
                return (
                    f"The cap of {self.cap} claims is reached: {claim_id} stays waiting"
                )
            self.started.append(claim_id)
        try:
            error = try_claim(claim_id)
        except StopBatch:
            self.outcomes[claim_id] = "failed"
            raise
        settle(claim_id)
        outcome, line = outcome_line(claim_id, error)
        self.outcomes[claim_id] = outcome
        print(line, flush=True)
        return line

    def unfinished(self) -> str | None:
        """Say what stops the run finishing, or None when no claim was missed."""
        waiting = claims_in_queue()
        owed = [
            c["claim_id"]
            for c in waiting
            if c["claim_id"] in self.started and c["status"] == "failed"
        ]
        if owed:
            return f"Not finished: {', '.join(owed)} failed and must be tried again."
        missed = [c["claim_id"] for c in waiting if c["claim_id"] not in self.started]
        if missed and (not self.cap or len(self.started) < self.cap):
            return (
                f"Not finished: {len(missed)} claims are still waiting inside the cap,"
                f" such as {', '.join(missed[:5])}. Work them first."
            )
        return None


def make_tools(run: Run) -> list[BaseTool]:
    """Build the orchestrator's tools, which share the state of one run."""

    @tool
    def list_waiting_claims() -> str:
        """List the claims the run may work: waiting ones and failed ones to retry."""
        keep = ("claim_id", "claim_type", "summary", "amount_claimed", "submitted_on")
        return json.dumps(
            [
                {key: c[key] for key in (*keep, "status", "failure")}
                for c in claims_in_queue()
            ]
        )

    @tool
    def write_todos(todos: list[Todo]) -> str:
        """Replace the run's to-do list, which the handlers watch on the dashboard."""
        body = {"todos": [todo.model_dump() for todo in todos]}
        call_backend("PUT", f"/api/runs/{run.run_id}/todos", body)
        return f"Saved {len(todos)} items"

    @tool
    def work_claim(claim_id: str) -> str:
        """Hand one claim to a new claim agent, which decides it and reports a line."""
        return run.work(claim_id)

    @tool
    def finish_run(summary: str) -> str:
        """Finish the run with a short summary for the handlers."""
        if reason := run.unfinished():
            return reason
        run.summary = summary
        run.finished = True
        call_backend(
            "POST",
            f"/api/runs/{run.run_id}/finish",
            {"status": "finished", "summary": summary},
        )
        return "Run finished"

    return [list_waiting_claims, write_todos, work_claim, finish_run]


def stop_run(run: Run, reason: str) -> None:
    """End a run that did not finish, saying why."""
    if run.summary is None:
        run.summary = reason
        call_backend(
            "POST",
            f"/api/runs/{run.run_id}/finish",
            {"status": "stopped", "summary": reason},
        )


def run_queue(cap: int, llm: BaseChatModel | None = None) -> None:
    """Run the orchestrator once over the queue, working at most cap claims."""
    for claim in call_backend("GET", "/api/claims"):
        if claim["status"] == "in_progress":
            call_backend(
                "POST",
                f"/api/claims/{claim['claim_id']}/failure",
                {"error": "The run was interrupted", "counts": True},
            )
    run = Run(call_backend("POST", "/api/runs", {"cap": cap})["run_id"], cap)
    agent = create_agent(
        llm or main.model(),
        tools=make_tools(run),
        system_prompt=call_backend("GET", "/api/instructions")["queue"],
        checkpointer=InMemorySaver(),
    )
    limit = f"at most {cap} claims" if cap else "no cap on the number of claims"
    try:
        agent.invoke(
            {
                "messages": [
                    {"role": "user", "content": f"Run the queue, with {limit}."}
                ]
            },
            config={"configurable": {"thread_id": f"run-{run.run_id}"}},
        )
        stop_run(run, "The agent ended without finishing the run")
    except StopBatch as stop:
        stop_run(run, str(stop))
        print(stop, flush=True)
    except KeyboardInterrupt:
        stop_run(run, "Stopped by the user")
        raise
    except Exception as error:
        stop_run(run, f"The run stopped: {describe(error)}")
        print(f"The run stopped: {describe(error)}", flush=True)
    totals = Counter(run.outcomes.values())
    counts = ", ".join(f"{totals[name]} {name}" for name in sorted(totals))
    print(f"Worked {totals.total()} claims: {counts or 'none to work'}")
    if run.finished:
        print(run.summary)
