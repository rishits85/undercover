"""A version's scores: the averages of the whole-set evaluations rounds ran on it.

Only a round's finished evaluations of a whole set count, never one started on
the Scoreboard, a tiny one or a stopped one. A grade is averaged over the runs
that have one.
"""

from sqlalchemy import Connection, select

from backend.database import runs
from backend.models import Evaluation, Scores, VersionScores
from backend.runs import find_run, to_evaluation

AVERAGED = (
    "decision_accuracy",
    "accuracy",
    "cost_of_mistakes",
    "straight_through",
    "cost_per_claim",
    "seconds_per_claim",
)


def round_evaluations(
    db: Connection, version: int, labelled_set: str
) -> list[Evaluation]:
    """The finished whole-set evaluations that rounds ran on a version, in order."""
    run_ids = db.execute(
        select(runs.c.run_id)
        .where(
            (runs.c.kind == "evaluation")
            & (runs.c.version == version)
            & (runs.c.labelled_set == labelled_set)
            & ~runs.c.tiny
            & runs.c.round_id.is_not(None)
            & (runs.c.status == "finished")
        )
        .order_by(runs.c.run_id)
    ).scalars()
    return [to_evaluation(db, find_run(db, run_id)) for run_id in list(run_ids)]


def average(evaluations: list[Evaluation]) -> Scores | None:
    """The average of some evaluations' measures, or None with none to average."""
    if not evaluations:
        return None
    count = len(evaluations)
    means = {
        name: round(sum(getattr(e.measures, name) for e in evaluations) / count, 6)
        for name in AVERAGED
    }
    graded = [e.measures.grade for e in evaluations if e.measures.grade is not None]
    grade = round(sum(graded) / len(graded), 3) if graded else None
    return Scores(runs=count, grade=grade, **means)


def version_scores(db: Connection, version: int) -> VersionScores:
    """A version's scores on the evaluation set and on the held-out set."""
    return VersionScores(
        evaluation=average(round_evaluations(db, version, "evaluation")),
        held_out=average(round_evaluations(db, version, "held_out")),
    )
