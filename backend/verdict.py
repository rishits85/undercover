"""The rule that keeps or rolls back a new version, from its held-out scores.

As in labs/week2day5.ipynb: a new version is kept when it meets the business's
objectives, at least one measure improves by more than its noise and none gets
worse by more than its tolerance. Accuracy and the grade are compared as
differences, cost and time as fractions of the old value. A version with no
grade is rolled back. The settings are the round's, as they stood when it began.
"""

from backend.models import Scores, Settings

AS_DIFFERENCES = ("accuracy", "grade")
AS_FRACTIONS = ("cost_per_claim", "seconds_per_claim")
RULE = (
    "A new version is kept when it meets the objectives on the held-out set, at"
    " least one measure improves by more than its noise and none gets worse by more"
    " than its tolerance. Accuracy and the grade are compared as differences, cost"
    " and time per claim as fractions of the old value. A version with no grade is"
    " rolled back."
)


def compare(
    new: Scores, old: Scores, settings: Settings
) -> tuple[list[str], list[str]]:
    """Which measures got better by more than the noise, and which got worse by
    more than the tolerance."""
    noise, tolerance = settings.noise, settings.tolerance
    better, worse = [], []
    for name in AS_DIFFERENCES:
        new_value, old_value = getattr(new, name), getattr(old, name)
        if new_value is None or old_value is None:
            continue
        if new_value > old_value + getattr(noise, name):
            better.append(name)
        if new_value < old_value - getattr(tolerance, name):
            worse.append(name)
    for name in AS_FRACTIONS:
        new_value, old_value = getattr(new, name), getattr(old, name)
        if new_value < old_value * (1 - getattr(noise, name)):
            better.append(name)
        if new_value > old_value * (1 + getattr(tolerance, name)):
            worse.append(name)
    return better, worse


def keep_or_roll_back(
    new: Scores | None, old: Scores | None, settings: Settings
) -> tuple[bool, str]:
    """Decide whether to keep a new version, saying why."""
    if new is None:
        return False, "its evaluations didn't all finish"
    if new.grade is None:
        return False, "it has no grade"
    if old is None:
        return False, "there were no scores to compare it with"
    return weigh(new, old, settings)


def weigh(new: Scores, old: Scores, settings: Settings) -> tuple[bool, str]:
    """Apply the rule to a new version's scores against the current version's."""
    objectives = settings.objectives
    floors = (("accuracy", objectives.accuracy), ("grade", objectives.grade))
    missed = [name for name, floor in floors if getattr(new, name) < floor]
    better, worse = compare(new, old, settings)
    if missed:
        return False, f"it missed the objectives on {', '.join(missed)}"
    if worse:
        return False, f"{', '.join(worse)} got worse"
    if not better:
        return False, "no measure improved by more than the noise"
    return True, f"{', '.join(better)} improved"
