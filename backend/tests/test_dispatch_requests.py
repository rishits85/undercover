import httpx
import pytest

from backend import agent_client


def service(monkeypatch, answer):
    """Stand in for the agent service with one answer, keeping what it was sent."""
    sent = []

    def handle(request):
        sent.append((request.url.path, request.read().decode()))
        return answer(request)

    monkeypatch.setattr(
        agent_client,
        "client",
        lambda: httpx.Client(
            base_url=agent_client.DEFAULT_URL, transport=httpx.MockTransport(handle)
        ),
    )
    return sent


def test_a_dispatch_request_reaches_the_service_with_n(monkeypatch, client):
    sent = service(
        monkeypatch, lambda request: httpx.Response(202, json={"status": "accepted"})
    )
    response = client.post("/api/dispatch-requests", json={"concurrency": 7})
    assert response.status_code == 202
    assert sent == [("/api/dispatches", '{"concurrency":7}')]
    assert client.get("/api/dispatches/latest").status_code == 404


def test_a_refusal_is_passed_on(monkeypatch, client):
    service(
        monkeypatch,
        lambda request: httpx.Response(
            409, json={"detail": "A dispatch or evaluation is already running"}
        ),
    )
    response = client.post("/api/dispatch-requests", json={"concurrency": 3})
    assert response.status_code == 409
    assert response.json()["detail"] == "A dispatch or evaluation is already running"


def test_a_service_that_isnt_running_is_named(monkeypatch, client):
    def refuse(request):
        raise httpx.ConnectError("Connection refused", request=request)

    service(monkeypatch, refuse)
    response = client.post("/api/dispatch-requests", json={"concurrency": 3})
    assert response.status_code == 503
    assert response.json()["detail"].startswith("The agent's service isn't running")


@pytest.mark.parametrize("body", [{"concurrency": 0}, {"concurrency": 26}, {}])
def test_a_dispatch_request_needs_1_to_25_agents(client, body):
    assert client.post("/api/dispatch-requests", json=body).status_code == 422


def test_an_evaluation_request_passes_the_set_tiny_and_n(monkeypatch, client):
    sent = service(
        monkeypatch, lambda request: httpx.Response(202, json={"status": "accepted"})
    )
    body = {"labelled_set": "held_out", "tiny": True, "concurrency": 5}
    assert client.post("/api/evaluation-requests", json=body).status_code == 202
    assert sent == [
        ("/api/evaluations", '{"labelled_set":"held_out","tiny":true,"concurrency":5}')
    ]
    assert client.get("/api/evaluations").json() == []
