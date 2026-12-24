"""The HTTP API, end to end on the demo database."""

import io
import json
import re
import sqlite3
import time

import pytest
from docx import Document
from fastapi.testclient import TestClient

from api.app import create_app
from config.settings import Settings


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    """Built with today's date, as a real first start would."""
    path = tmp_path_factory.mktemp("api") / "keel.db"
    settings = Settings(db_path=path, _env_file=None, anthropic_api_key=None)
    with TestClient(create_app(settings)):
        pass
    return path


@pytest.fixture
def make_client(database, tmp_path):
    clients = []

    def make(**overrides):
        path = tmp_path / f"copy{len(clients)}.db"
        source, copy = sqlite3.connect(database), sqlite3.connect(path)
        source.backup(copy)
        source.close()
        copy.close()
        settings = Settings(db_path=path, _env_file=None, anthropic_api_key=None,
                            **{"requests_per_minute": 1000, **overrides})
        client = TestClient(create_app(settings))
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines()
            if line.startswith("data: ")]


@pytest.mark.parametrize("path", [
    "/health", "/ready", "/api/status", "/api/portfolio", "/api/shipments",
    "/api/shipments/KL-1001", "/api/shipments/KL-1001/mitigations", "/api/suppliers",
    "/api/escalations", "/api/findings/1", "/api/learning", "/api/runs", "/api/runs/1",
    "/api/plans", "/api/plans/frontier", "/api/plans/preview?budget=250000", "/api/model",
    "/api/assistant/conversations", "/openapi.json",
])
def test_every_read_endpoint_works(client, path):
    response = client.get(path)
    assert response.status_code == 200, response.text
    assert response.headers["x-request-id"]


@pytest.mark.parametrize("path", [
    "/api/shipments/nope", "/api/shipments/nope/mitigations", "/api/shipments/nope/brief.docx",
    "/api/findings/99999", "/api/runs/99999",
    "/api/assistant/conversations/00000000-0000-0000-0000-000000000000",
])
def test_missing_things_are_404(client, path):
    assert client.get(path).status_code == 404


def test_portfolio_numbers_are_consistent(client):
    body = client.get("/api/portfolio").json()
    assert body["counts"]["escalations"] == len(body["escalations"])
    assert body["risk"]["expected_cost"] == pytest.approx(
        sum(s["forecast"]["expected_cost"] for s in body["shipments"]), rel=0.001)
    assert body["risk"]["p95_cost"] > body["risk"]["p80_cost"] > body["risk"]["expected_cost"] * 0.8


def test_a_decision_leaves_the_queue_and_teaches(client):
    item = client.get("/api/escalations").json()["escalations"][0]
    response = client.post(f"/api/findings/{item['finding_id']}/feedback",
                           json={"decision": "overridden", "reviewer_note": "Handled."})
    assert response.status_code == 200
    assert response.json()["adjustment_profile"]["suggested_stance"] != "neutral"
    waiting = [e["finding_id"] for e in client.get("/api/escalations").json()["escalations"]]
    assert item["finding_id"] not in waiting
    detail = client.get(f"/api/findings/{item['finding_id']}").json()
    assert detail["human_review"]["reviewer_note"] == "Handled."


def test_feedback_is_validated(client):
    assert client.post("/api/findings/1/feedback", json={"decision": "maybe"}).status_code == 422
    assert client.post("/api/findings/99999/feedback",
                       json={"decision": "approved"}).status_code == 404


def test_a_pass_runs_in_the_background(client):
    response = client.post("/api/runs")
    assert response.status_code == 202
    run_id = response.json()["id"]
    for _ in range(100):
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] != "running":
            break
        time.sleep(0.1)
    assert run["status"] == "complete"
    assert run["shipments_checked"] == len(run["findings"]) == 14


def test_a_plan_is_proposed_then_decided_once(client):
    plan = client.post("/api/plans", json={"budget": 250000}).json()
    assert plan["status"] == "proposed" and plan["cost"] <= 250000
    url = f"/api/plans/{plan['id']}/decision"
    decided = client.post(url, json={"status": "approved", "note": "Go."}).json()
    assert decided["status"] == "approved" and decided["decided_at"]
    assert client.post(url, json={"status": "rejected"}).status_code == 409
    assert client.post("/api/plans", json={"budget": 1}).status_code == 422


def test_the_brief_is_a_real_word_document(client):
    response = client.get("/api/shipments/KL-1001/brief.docx")
    document = Document(io.BytesIO(response.content))
    content = "\n".join(p.text for p in document.paragraphs)
    assert "KL-1001" in content and "Hamburg" in content
    assert len(document.tables) == 2


def test_the_assistant_streams_and_remembers(client):
    first = events(client.post("/api/assistant", json={"message": "Why is KL-1001 late?"}))
    assert [e["type"] for e in first] == ["start", "tool", "text", "done"]
    conversation = first[0]["conversation_id"]
    client.post("/api/assistant",
                json={"message": "What can we do about KL-1001?", "conversation_id": conversation})
    stored = client.get(f"/api/assistant/conversations/{conversation}").json()["messages"]
    assert [m["role"] for m in stored] == ["user", "assistant"] * 2
    assert client.get("/api/assistant/conversations").json()["conversations"][0]["messages"] == 4


# -- access control ---------------------------------------------------------

WRITES = [
    ("/api/runs", None), ("/api/findings/1/feedback", {"decision": "approved"}),
    ("/api/plans", {"budget": 1000}), ("/api/plans/1/decision", {"status": "approved"}),
]
QUESTION = ("/api/assistant", {"message": "Why is KL-1001 late?"})


@pytest.mark.parametrize("path, body", WRITES)
def test_read_only_mode_blocks_every_write(make_client, path, body):
    assert make_client(read_only=True).post(path, json=body).status_code == 403


def test_a_read_only_demo_answers_without_a_model_or_a_record(make_client):
    client = make_client(read_only=True, llm_api_key="never-spent")
    path, body = QUESTION
    done = events(client.post(path, json=body))[-1]
    assert done["type"] == "done" and done["model"] == "offline"
    assert client.get("/api/assistant/conversations").json() == {"conversations": []}
    assert client.get("/api/status").json()["assistant"] == "offline"


@pytest.mark.parametrize("path, body", [*WRITES, QUESTION])
def test_an_api_key_guards_every_write(make_client, path, body):
    client = make_client(keel_api_key="secret")
    assert client.post(path, json=body).status_code == 401
    assert client.post(path, json=body,
                       headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/portfolio").status_code == 200


def test_the_right_key_is_accepted(make_client):
    response = make_client(keel_api_key="secret").post(
        "/api/findings/1/feedback", json={"decision": "approved"},
        headers={"Authorization": "Bearer secret"})
    assert response.status_code == 200


def test_every_write_route_is_guarded(make_client):
    """A new POST endpoint that forgets `protected` fails here."""
    client = make_client(read_only=True)
    paths = [path for path, methods in client.get("/openapi.json").json()["paths"].items()
             if set(methods) - {"get"}]
    paths.remove(QUESTION[0])
    assert len(paths) == len(WRITES)
    for path in paths:
        response = client.post(re.sub(r"{\w+}", "1", path), json={})
        assert response.status_code == 403, path


def test_writes_are_rate_limited(make_client):
    client = make_client(requests_per_minute=3)
    codes = [client.post("/api/findings/1/feedback", json={"decision": "approved"}).status_code
             for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_unexpected_errors_do_not_leak(make_client, monkeypatch):
    client = make_client()

    def explode(*_, **__):
        raise RuntimeError("secret detail")

    monkeypatch.setattr("services.memory_service.MemoryService.list_runs", explode)
    response = client.get("/api/runs")
    assert response.status_code == 500
    assert "secret detail" not in response.text and "Reference" in response.json()["detail"]


def test_placeholder_keys_count_as_no_key():
    for value in ("", "  ", "sk-ant-api03-your-key-here"):
        assert not Settings(_env_file=None, anthropic_api_key=value).llm_enabled
    assert Settings(_env_file=None, anthropic_api_key="sk-ant-real").llm_enabled
