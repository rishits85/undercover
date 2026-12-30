"""The judge: Jev grades each explanation in an evaluation against the handler's.

It runs in the backend, which holds the handlers' decisions, so the held-out
set's reasons never leave it. The call to OpenRouter's Decisions endpoint is
written once, here, since the endpoint is in alpha. As in labs/week2day5.ipynb,
one call asks three questions: a grade from F to A, and whether the agent gave
the same grounds and the same section as the handler. The score is Jev's score,
and the letter is the level with the highest probability, never the score
rounded. A claim the agent didn't decide is an F without asking. With MODEL_NAME
set, as on the free models, the judge isn't called and nothing is graded.
"""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache
from typing import Any

from openrouter import OpenRouter
from openrouter.components import DecisionsNoulAnswer, DecisionsScoreAnswer
from openrouter.utils.retries import BackoffStrategy, RetryConfig

JEV = "typesafe/jev-1.13"
DEFAULT_ORIGIN = "https://openrouter.ai"
TIMEOUT_MS = 10_000
NO_RETRIES = RetryConfig("none", BackoffStrategy(0, 0, 1, 0), False)

# Jev numbers the grades by their position in the list, so F is 0 and A is 3
RUBRIC = {
    "F": "different grounds from the handler's reason, or it contradicts the"
    " handler's reason",
    "C": "partly the same as the handler's reason: one of the handler's grounds or"
    " the section is missing, or it adds a ground the handler did not give",
    "B": "the same grounds and the same section of the policy wording as the"
    " handler's reason",
    "A": "the same grounds and section as the handler's reason, and clearly better"
    " expressed: clearer for the customer, with the section and the figures,"
    " shorter, and no jargon",
}
GRADES = list(RUBRIC)

QUESTIONS: dict[str, Any] = {
    "grade": {
        "type": "score",
        "instructions": "An expert claims handler decided a travel insurance claim"
        " and gave `handler.reason`, resting on `handler.reference`. Grade how well"
        " `agent.rationale` explains the same decision.",
        "criteria": [f"{letter}: {text}" for letter, text in RUBRIC.items()],
    },
    "same_grounds": {
        "type": "noul",
        "instructions": "`agent.rationale` gives the same main grounds for the"
        " decision as `handler.reason`",
    },
    "same_section": {
        "type": "noul",
        "instructions": "`agent.rationale` refers to the same section of the policy"
        " wording as `handler.reference`",
    },
}

log = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class Grade:
    """Jev's grade on one claim, with its two checks as probabilities."""

    score: float
    letter: str
    same_grounds: float
    same_section: float
    cost: float


UNDECIDED = Grade(score=0.0, letter="F", same_grounds=0.0, same_section=0.0, cost=0.0)


@dataclass(frozen=True)
class ToGrade:
    """One claim to grade: the handler's decision beside the agent's, if any."""

    claim_id: str
    handler: dict[str, str]
    """The handler's decision, reason and reference."""
    agent: dict[str, str] | None
    """The agent's decision and rationale, or None when it didn't decide."""


def is_on() -> bool:
    """Say whether to call the judge: not with MODEL_NAME, as on the free models."""
    return not os.getenv("MODEL_NAME")


@cache
def origin() -> str:
    """Return the Decisions endpoint's origin, read once from OPENROUTER_URL."""
    return (os.getenv("OPENROUTER_URL") or DEFAULT_ORIGIN).rstrip("/")


def client() -> OpenRouter:
    """Return the OpenRouter client; the tests replace this."""
    return OpenRouter(api_key=os.getenv("OPENROUTER_API_KEY", ""))


def grade_claim(handler: dict[str, str], agent: dict[str, str]) -> Grade:
    """Ask Jev to grade the agent's rationale against the handler's reason."""
    response = client().alpha.decisions.create(
        model=JEV,
        state={"handler": handler, "agent": agent},
        questions=QUESTIONS,
        server_url=origin(),
        timeout_ms=TIMEOUT_MS,
        retries=NO_RETRIES,
    )
    grade = response.answers["grade"]
    grounds = response.answers["same_grounds"]
    section = response.answers["same_section"]
    if not (
        isinstance(grade, DecisionsScoreAnswer)
        and isinstance(grounds, DecisionsNoulAnswer)
        and isinstance(section, DecisionsNoulAnswer)
    ):
        raise TypeError("The judge answered with the wrong kinds of answer")
    probabilities = grade.probabilities or {}
    most_likely = max(probabilities, key=lambda level: probabilities[level])
    return Grade(
        score=grade.score,
        letter=GRADES[int(most_likely)],
        same_grounds=grounds.noul,
        same_section=section.noul,
        cost=response.usage.cost or 0.0,
    )


def grade_or_none(claim: ToGrade) -> Grade | None:
    """Grade one claim, an undecided one as an F, or None if the judge couldn't."""
    if claim.agent is None:
        return UNDECIDED
    try:
        return grade_claim(claim.handler, claim.agent)
    except Exception as error:
        # A claim the judge can't grade, from a timeout or an error, isn't graded
        log.warning("The judge couldn't grade %s: %s", claim.claim_id, error)
        return None


def grade_evaluation(claims: list[ToGrade]) -> dict[str, Grade | None]:
    """Grade an evaluation's claims in parallel, each call within its timeout."""
    if not is_on() or not claims:
        return {}
    with ThreadPoolExecutor(max_workers=len(claims)) as pool:
        grades = pool.map(grade_or_none, claims)
    return {claim.claim_id: grade for claim, grade in zip(claims, grades, strict=True)}
