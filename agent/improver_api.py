"""The improver's calls to the backend, apart from the claim agent's client.

The claim agent's client, agent/api.py, has no way to a round, a score or the
handlers' decisions, and this one is the improver's alone. It reaches the backend
through api.call, so the backend's address is still in one place.
"""

from typing import Any

from agent.api import call


def create_round(started_by: str) -> dict[str, Any]:
    return call("POST", "/rounds", {"started_by": started_by})


def get_round(round_id: int) -> dict[str, Any]:
    return call("GET", f"/rounds/{round_id}")


def get_round_view(round_id: int) -> dict[str, Any]:
    """What the improver reads: nothing from the held-out set but its scores."""
    return call("GET", f"/rounds/{round_id}/view")


def get_improver_instructions(round_id: int) -> str:
    return call("GET", f"/rounds/{round_id}/instructions")["instructions"]


def record_round_stage(round_id: int, stage: str, progress: int) -> dict[str, Any]:
    body = {"stage": stage, "progress": progress}
    return call("POST", f"/rounds/{round_id}/stage", body)


def record_change_proposal(round_id: int, change: dict[str, Any]) -> dict[str, Any]:
    """Record a proposed change: instructions, model, reasoning_effort and reason."""
    return call("POST", f"/rounds/{round_id}/change-proposals", change)


def record_recipe_proposal(round_id: int, recipe: dict[str, Any]) -> dict[str, Any]:
    """Record a proposed recipe: recipe and reason."""
    return call("POST", f"/rounds/{round_id}/recipe-proposals", recipe)


def record_proposal_decision(
    proposal_id: int, decision: str, message: str, handler: str
) -> dict[str, Any]:
    body = {"decision": decision, "message": message, "handler": handler}
    return call("POST", f"/proposals/{proposal_id}/decided", body)


def create_version(round_id: int, proposal_id: int) -> dict[str, Any]:
    body = {"proposal_id": proposal_id}
    return call("POST", f"/rounds/{round_id}/versions", body)


def create_recipe(round_id: int, proposal_id: int) -> dict[str, Any]:
    body = {"proposal_id": proposal_id}
    return call("POST", f"/rounds/{round_id}/recipes", body)


def decide_round_verdict(round_id: int) -> dict[str, Any]:
    return call("POST", f"/rounds/{round_id}/verdict")


def finish_round(round_id: int) -> dict[str, Any]:
    return call("POST", f"/rounds/{round_id}/finish")


def fail_round(round_id: int, error: str) -> dict[str, Any]:
    return call("POST", f"/rounds/{round_id}/failure", {"error": error})


def record_improver_call(round_id: int, model_call: dict[str, Any]) -> dict[str, Any]:
    """Record one model call: model, input_tokens, output_tokens and cost."""
    return call("POST", f"/rounds/{round_id}/model-calls", model_call)


def stop_working_rounds() -> list[dict[str, Any]]:
    return call("POST", "/rounds/stop-working")
