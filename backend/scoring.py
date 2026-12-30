"""Scoring an evaluation against the handlers' decisions, with the labs' measures.

The grade is the judge's average over the claims it graded, left out when it
graded none.

A claim the agent didn't decide counts as a referral. A wrongful decline costs
$1,500, a wrongful approval its payout whether or not it was paid, a needless
referral $50, and a wrong amount on a right approval the difference.
"""

from dataclasses import dataclass

from backend.models import DecisionKind, Measures

WRONGFUL_DECLINE = 1500.0
NEEDLESS_REFERRAL = 50.0
PAYOUT_TOLERANCE = 1.0


@dataclass(frozen=True)
class Answer:
    decision: DecisionKind
    payout: float


def is_right(agent: Answer, handler: Answer) -> bool:
    """True when the decision matches the handler's and the payout is within $1."""
    return (
        agent.decision == handler.decision
        and abs(agent.payout - handler.payout) <= PAYOUT_TOLERANCE
    )


def mistake_cost(agent: Answer, handler: Answer) -> float:
    """What the agent's answer costs UnderCover, against the handler's decision."""
    if agent.decision == handler.decision:
        if agent.decision == "approve":
            return round(abs(agent.payout - handler.payout), 2)
        return 0.0
    if agent.decision == "decline":
        return WRONGFUL_DECLINE
    if agent.decision == "approve":
        return agent.payout
    return NEEDLESS_REFERRAL


@dataclass(frozen=True)
class Scored:
    """One claim's answer beside the handler's, with what it cost to work."""

    agent: Answer
    handler: Answer
    cost: float
    seconds: float
    grade: float | None
    """The judge's score from 0 (F) to 3 (A), or None if it wasn't graded."""


def average_grade(scored: list[Scored]) -> float | None:
    """The judge's average over the graded claims, or None if none was graded."""
    graded = [s.grade for s in scored if s.grade is not None]
    return round(sum(graded) / len(graded), 3) if graded else None


def measure(scored: list[Scored], run_seconds: float) -> Measures:
    """Score a whole evaluation: quality, cost and time."""
    count = len(scored) or 1
    return Measures(
        grade=average_grade(scored),
        decision_accuracy=sum(s.agent.decision == s.handler.decision for s in scored)
        / count,
        accuracy=sum(is_right(s.agent, s.handler) for s in scored) / count,
        cost_of_mistakes=round(
            sum(mistake_cost(s.agent, s.handler) for s in scored), 2
        ),
        straight_through=sum(s.agent.decision != "refer" for s in scored) / count,
        cost_per_claim=round(sum(s.cost for s in scored) / count, 6),
        seconds_per_claim=round(sum(s.seconds for s in scored) / count, 3),
        run_seconds=run_seconds,
    )
