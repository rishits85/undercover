from langchain_core.messages import SystemMessage

from agent import dispatcher, provider
from agent.tests.test_agent import StubModel
from agent.tests.test_dispatcher import decide
from backend.tests.test_configuration import add_version


def stub_for(monkeypatch, *claim_ids):
    """A stub that refers each claim, keeping the versions it is built for."""
    built = []
    stub = StubModel(messages=iter([m for c in claim_ids for m in decide(c)]))

    def model(configuration):
        built.append(configuration)
        return stub

    monkeypatch.setattr(provider, "model", model)
    return stub, built


def test_a_dispatch_works_its_claims_on_the_current_version(
    monkeypatch, client, database, only
):
    add_version(database, 2)
    only("CLM-1001")
    stub, built = stub_for(monkeypatch, "CLM-1001")
    run_id = dispatcher.run_dispatch(1)
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["version"] == 2
    assert (run["model"], run["reasoning_effort"]) == (
        "google/gemini-3.5-flash-lite",
        "minimal",
    )
    assert {c["version"] for c in built} == {2}
    system = stub.prompts[0][0]
    assert isinstance(system, SystemMessage)
    assert system.content == "Instructions 2"


def test_an_evaluation_works_the_version_it_is_given(monkeypatch, client, database):
    add_version(database, 2, status="on_trial")
    stub, built = stub_for(monkeypatch, *(f"CLM-{n}" for n in range(1, 6)))
    run_id = dispatcher.run_evaluation("evaluation", True, 1, version=2)
    assert client.get(f"/api/runs/{run_id}").json()["version"] == 2
    assert client.get("/api/configuration").json()["version"] == 1
    assert {c["version"] for c in built} == {2}
    assert stub.prompts[0][0].content == "Instructions 2"


def test_with_model_name_a_run_records_that_model_at_default(monkeypatch, client, only):
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    only("CLM-1001")
    stub_for(monkeypatch, "CLM-1001")
    run = client.get(f"/api/runs/{dispatcher.run_dispatch(1)}").json()
    assert (run["model"], run["reasoning_effort"]) == ("openrouter/free", "default")
