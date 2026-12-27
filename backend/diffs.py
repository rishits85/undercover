"""Diffs of the claim agent's instructions and the improver's recipe, with difflib,
as labs/week2day5.ipynb shows them, for the dashboard's one diff view."""

import difflib
from typing import Literal

from backend.models import DiffLine

CONTEXT = 2
HEADER_LINES = 2
"""unified_diff starts with two lines naming the files, which a diff view skips."""
KINDS: dict[str, Literal["added", "removed", "same"]] = {
    "+": "added",
    "-": "removed",
    " ": "same",
}


def diff_lines(old: str, new: str) -> list[DiffLine]:
    """The lines that changed from one text to the next, with a little around them.

    A gap stands between two parts of the text that are far apart.
    """
    found: list[DiffLine] = []
    lines = difflib.unified_diff(
        old.splitlines(), new.splitlines(), lineterm="", n=CONTEXT
    )
    for number, line in enumerate(lines):
        if number < HEADER_LINES:
            continue
        if line.startswith("@@"):
            if found:
                found.append(DiffLine(kind="gap", text=""))
            continue
        found.append(DiffLine(kind=KINDS[line[:1]], text=line[1:]))
    return found


def describe_change(old: str, new: str) -> str:
    """Say in a few words how many lines a change adds and removes."""
    lines = diff_lines(old, new)
    added = sum(line.kind == "added" for line in lines)
    removed = sum(line.kind == "removed" for line in lines)
    if not (added or removed):
        return "No change to the instructions"
    lines_word = "line" if added == 1 else "lines"
    return f"{added} {lines_word} added and {removed} removed"
