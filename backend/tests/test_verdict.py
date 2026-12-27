import json

import pytest

from backend.database import DATA, load
from backend.models import Scores, Settings
from backend.verdict import keep_or_roll_back

SETTINGS = Settings(
    settings_id=1,
    approval_limit=1000,
    changed_by="UnderCover",
    changed_at="2026-12-27T09:00:00+00:00",
    **json.loads((DATA / "improvement.json").read_text()),
)
OLD = Scores(
    runs=2,
    decision_accuracy=0.64,
    accuracy=0.60,
    grade=1.40,
    cost_of_mistakes=1600,
    straight_through=0.9,
    cost_per_claim=0.0010,
    seconds_per_claim=10.0,
)


def new(**changes):
    return OLD.model_copy(update=changes)


def test_the_settings_are_the_labs():
    assert load("improvement.json")["noise"]["accuracy"] == 0.1


@pytest.mark.parametrize(
    ("scores", "kept", "why"),
    [
        # 0.72 is 0.12 above 0.60, more than the noise of 0.10
        (new(accuracy=0.72), True, "accuracy improved"),
        # 0.68 is only 0.08 above: within the noise
        (new(accuracy=0.68), False, "no measure improved by more than the noise"),
        # A grade 0.2 up, more than its noise of 0.15
        (new(grade=1.60), True, "grade improved"),
        # Cost and time are fractions: 0.00084 is 16% under 0.0010, past 15%
        (new(cost_per_claim=0.00084), True, "cost_per_claim improved"),
        (
            new(seconds_per_claim=8.6),
            False,
            "no measure improved by more than the noise",
        ),
        (new(seconds_per_claim=8.4), True, "seconds_per_claim improved"),
        # Better accuracy, but time 30% longer, past its tolerance of 25%
        (
            new(accuracy=0.72, seconds_per_claim=13.0),
            False,
            "seconds_per_claim got worse",
        ),
        # 24% longer is within the tolerance
        (new(accuracy=0.72, seconds_per_claim=12.4), True, "accuracy improved"),
        # Cost may double: 2.1 times the old cost is past it, 1.9 times isn't
        (new(accuracy=0.72, cost_per_claim=0.0021), False, "cost_per_claim got worse"),
        (new(accuracy=0.72, cost_per_claim=0.0019), True, "accuracy improved"),
        # A grade 0.2 down is past its tolerance of 0.15
        (new(accuracy=0.72, grade=1.20), False, "grade got worse"),
        # Under the floors of 0.6 accuracy and a grade of 1
        (
            new(accuracy=0.55, grade=1.6),
            False,
            "it missed the objectives on accuracy",
        ),
        (new(accuracy=0.72, grade=0.9), False, "it missed the objectives on grade"),
        (new(grade=None), False, "it has no grade"),
    ],
)
def test_keep_or_roll_back(scores, kept, why):
    assert keep_or_roll_back(scores, OLD, SETTINGS) == (kept, why)


def test_a_version_without_its_evaluations_is_rolled_back():
    assert keep_or_roll_back(None, OLD, SETTINGS) == (
        False,
        "its evaluations didn't all finish",
    )
    assert keep_or_roll_back(new(accuracy=0.9), None, SETTINGS)[0] is False


def test_an_old_version_with_no_grade_is_compared_on_the_rest():
    old = OLD.model_copy(update={"grade": None})
    assert keep_or_roll_back(new(accuracy=0.72), old, SETTINGS) == (
        True,
        "accuracy improved",
    )
