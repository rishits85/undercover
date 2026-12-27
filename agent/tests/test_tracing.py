from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage

from agent import dispatcher, harness, provider, tracing
from agent.tests.test_agent import StubModel
from agent.tests.test_dispatcher import decide


class Recorder(BaseCallbackHandler):
    """Stands in for Langfuse's handler and keeps the metadata of each chain run."""

    def __init__(self):
        self.metadata = []

    def on_chain_start(self, serialized, inputs, **kwargs):
        self.metadata.append(kwargs.get("metadata") or {})


def test_tracing_is_off_without_the_keys():
    assert tracing.trace_config("CLM-1001", "thread-1", "") == {}
    tracing.flush_traces()


def test_a_claim_run_goes_in_the_claims_session(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    recorder = Recorder()
    monkeypatch.setattr(tracing, "handler", lambda: recorder)

    config = tracing.trace_config("CLM-1001", "thread-1", "")
    assert config.get("metadata") == {"langfuse_session_id": "CLM-1001 thread-1"}

    stub = StubModel(messages=iter([AIMessage(content="Nothing to do.")]))
    harness.run_claim_graph("CLM-1001", "thread-1", stub)
    assert recorder.metadata
    assert {m.get("langfuse_session_id") for m in recorder.metadata} == {
        "CLM-1001 thread-1"
    }


def test_flush_sends_the_buffered_traces(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    flushed = []

    class Client:
        def flush(self):
            flushed.append(True)

    monkeypatch.setattr(tracing, "get_client", Client)
    tracing.flush_traces()
    assert flushed == [True]


class RootRecorder(BaseCallbackHandler):
    """Keeps the metadata of each chain run that starts a trace of its own."""

    def __init__(self):
        self.roots = []

    def on_chain_start(self, serialized, inputs, *, parent_run_id=None, **kwargs):
        if parent_run_id is None:
            metadata = kwargs.get("metadata") or {}
            self.roots.append(
                (metadata.get("langfuse_session_id"), metadata.get("langfuse_tags"))
            )


def test_a_claim_worked_by_a_dispatch_is_a_tagged_trace_of_its_own(
    monkeypatch, client, only
):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    recorder = RootRecorder()
    monkeypatch.setattr(tracing, "handler", lambda: recorder)
    only("CLM-1001")
    work = StubModel(messages=iter(decide("CLM-1001")))
    monkeypatch.setattr(provider, "model", lambda _: work)

    run_id = dispatcher.run_dispatch(1)
    thread_id = client.get("/api/claims/CLM-1001").json()["thread_id"]
    assert recorder.roots == [(f"CLM-1001 {thread_id}", [f"dispatch-{run_id}"])]
