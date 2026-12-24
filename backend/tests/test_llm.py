"""Agents on a chat completions provider, against replies in the wire format."""

import asyncio
import json

import httpx2
import pytest

from agents import llm
from agents.assistant import Assistant
from agents.errors import explain
from agents.llm import ChatCompletions, ProviderError, simplify_schema
from agents.news import NewsSearch, SearchUnavailable
from agents.panel import UNSOURCED_CONFIDENCE_CAP, Judgments, RiskPanel
from agents.tools import Toolbox
from config.settings import GEMINI_URL, Settings
from tests.test_agents import SHIPMENT, judgment

STORY = {"title": "Hamburg port strike", "url": "https://real.example/a",
         "content": "Dockers walk out.", "published_date": "2026-12-20"}
SIGNATURE = {"google": {"thought_signature": "sig=="}}


@pytest.fixture
def slept(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)
    monkeypatch.setattr(llm.asyncio, "sleep", sleep)
    return waits


def client(handler, url=GEMINI_URL):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return ChatCompletions(url, "test-key", 5, http)


def news(handler):
    return NewsSearch(None, httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))


def call(name, arguments, identifier="c1", **extra):
    return {"id": identifier, "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}, **extra}


def completion(*calls, content=None, finish="stop"):
    return httpx2.Response(200, json={
        "model": "gemini-test", "usage": {"prompt_tokens": 50, "completion_tokens": 10},
        "choices": [{"index": 0, "finish_reason": finish, "message": {
            "role": "assistant", "content": content, "tool_calls": list(calls)}}]})


def stream(*deltas, finish="stop"):
    chunks = [{"model": "gemini-test", "choices": [{"index": 0, "delta": d}]} for d in deltas]
    chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
                   "usage": {"prompt_tokens": 50, "completion_tokens": 10}})
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body)


def ask(settings, handler, question="What is waiting?"):
    async def run():
        assistant = Assistant(settings, client(handler))
        return [e async for e in assistant.stream(question, [])]
    return asyncio.run(run())


# -- settings ---------------------------------------------------------------


def test_the_free_key_wins_and_picks_its_model(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setenv("ANTHROPIC_SEARCH_MAX_USES", "2")
    settings = Settings(_env_file=None)
    assert settings.model == "gemini-3.5-flash-lite" and settings.searches_per_agent == 2
    assert llm.make_client(settings, 5).provider == "Gemini"
    monkeypatch.delenv("GEMINI_API_KEY")
    assert Settings(_env_file=None).model.startswith("claude")


def test_a_blank_key_means_no_model():
    settings = Settings(_env_file=None, llm_api_key=" ", anthropic_api_key="")
    assert not settings.llm_enabled and llm.make_client(settings, 5) is None


# -- request shape ----------------------------------------------------------


def test_schemas_keep_only_what_every_provider_accepts(demo_settings):
    def keywords(schema):
        yield from (k for k in schema if k != "properties")
        for child in schema.get("properties", {}).values():
            yield from keywords(child)
        if "items" in schema:
            yield from keywords(schema["items"])

    schemas = [t["input_schema"] for t in Toolbox(demo_settings.db_path).schemas()]
    for schema in [*schemas, Judgments.model_json_schema()]:
        assert set(keywords(simplify_schema(schema))) <= {*llm.SCHEMA_KEYS, "items"}

    item = simplify_schema(Judgments.model_json_schema())["properties"]["judgments"]["items"]
    assert item["properties"]["evidence"]["items"]["required"] == ["summary", "url"]
    assert item["properties"]["why_material"]["type"] == "string"
    assert "why_material" not in item["required"]


# -- assistant --------------------------------------------------------------


@pytest.mark.parametrize("opening", [
    # OpenAI: arguments arrive in pieces, matched by index.
    [{"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                      "function": {"name": "get_escalations", "arguments": ""}}]},
     {"tool_calls": [{"index": 0, "function": {"arguments": '{"lim'}}]},
     {"tool_calls": [{"index": 0, "function": {"arguments": 'it":3}'}}]},
     {"tool_calls": [{"index": 1, "id": "c2", "type": "function",
                      "function": {"name": "get_suppliers", "arguments": "{}"}}]}],
    # Gemini: whole calls without an index, the first one signed.
    [{"tool_calls": [call("get_escalations", {"limit": 3}, extra_content=SIGNATURE)]},
     {"tool_calls": [call("get_suppliers", {}, "c2")]}],
    # Gemini again: every call claims index 0.
    [{"tool_calls": [{**call("get_escalations", {"limit": 3}), "index": 0},
                     {**call("get_suppliers", {}, "c2"), "index": 0}]}],
])
def test_the_assistant_loop_over_the_wire(demo_settings, opening):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        assert request.headers["authorization"] == "Bearer test-key"
        if len(requests) == 1:
            return stream(*opening, finish="tool_calls")
        return stream({"content": "Three findings "}, {"content": "are waiting."})

    events = ask(demo_settings, handler)
    assert [e["type"] for e in events] == ["tool", "tool", "text", "text", "done"]
    assert events[-1]["answer"] == "Three findings are waiting."
    assert events[-1]["model"] == "gemini-test" and events[-1]["input_tokens"] == 100

    system, user, assistant, *results = requests[1]["messages"]
    assert system["role"] == "system" and user["content"] == "What is waiting?"
    assert [c["function"]["name"] for c in assistant["tool_calls"]] == [
        "get_escalations", "get_suppliers"]
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"limit": 3}
    assert [r["tool_call_id"] for r in results] == ["c1", "c2"]
    assert "waiting" in json.loads(results[0]["content"])
    if "extra_content" in opening[0]["tool_calls"][0]:
        # Gemini rejects the next turn without its signature.
        assert assistant["tool_calls"][0]["extra_content"] == SIGNATURE


def test_broken_arguments_become_a_tool_error(demo_settings):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) > 1:
            return stream({"content": "Which shipment?"})
        return stream({"tool_calls": [{"function": {"name": "get_shipment",
                                                    "arguments": '{"shipment_id'}}]})

    events = ask(demo_settings, handler)
    assert events[0]["ok"] is False and events[-1]["type"] == "done"
    assert requests[1]["messages"][2]["tool_calls"][0]["function"]["arguments"] == "{}"


# -- failures ---------------------------------------------------------------

BUSY = [{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
    {"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"},
    {"retryDelay": "7s"}]}}]
SPENT = [{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
    {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}, {"retryDelay": "7s"}]}}]


def test_a_short_rate_limit_is_waited_out(demo_settings, slept):
    replies = [httpx2.Response(429, json=BUSY), httpx2.Response(503),
               stream({"content": "Hello."})]
    assert ask(demo_settings, lambda _: replies.pop(0))[-1]["answer"] == "Hello."
    assert slept == [8.0, 4.0]


@pytest.mark.parametrize("response, words", [
    (httpx2.Response(429, json=SPENT), "free Gemini quota is used up"),
    (httpx2.Response(400, json=[{"error": {"message": "API key not valid."}}]),
     "Gemini rejected the API key"),
    (httpx2.Response(404, json={}), "Check LLM_MODEL"),
])
def test_hopeless_errors_are_explained_at_once(demo_settings, slept, response, words):
    events = ask(demo_settings, lambda _: response)
    assert events[-1]["type"] == "error" and words in events[-1]["message"]
    assert slept == []


def test_an_unreachable_provider_is_named(demo_settings, slept):
    def handler(_):
        raise httpx2.ConnectError("refused")
    assert "Could not reach Gemini" in ask(demo_settings, handler)[-1]["message"]
    assert len(slept) == llm.ATTEMPTS - 1
    assert "localhost" in explain(ProviderError("localhost", 0, "ConnectError"))


# -- risk panel -------------------------------------------------------------


def panel(settings, script, search=lambda _: httpx2.Response(200, json={"results": [STORY]})):
    """`script(messages)` answers the specialists. The sceptic always agrees."""
    def handler(request):
        body = json.loads(request.content)
        if body["tools"][0]["function"]["name"] == "record_reviews":
            return completion(call("record_reviews", {"reviews": []}))
        return script(body["messages"])
    return RiskPanel(settings, client(handler), news(search))([SHIPMENT])


def searches_then_judges(**overrides):
    def script(messages):
        if messages[-1]["role"] != "tool":
            return completion(call("search_news", {"query": "Hamburg port strike"}))
        return completion(call("record_judgments", {"judgments": [judgment(**overrides)]}))
    return script


def test_specialists_search_and_cite_what_they_found(demo_settings):
    queries = []

    def search(request):
        queries.append(json.loads(request.content))
        assert request.headers["x-tavily-access-mode"] == "keyless"
        return httpx2.Response(200, json={"results": [STORY]})

    findings = panel(demo_settings, searches_then_judges(), search)
    assert {f["risk_domain"] for f in findings} == {"political", "tariff", "logistics"}
    assert all(f["evidence"][0]["source"] == STORY["url"] for f in findings)
    assert queries[0]["topic"] == "news" and len(queries) == 3


def test_invented_sources_still_cost_confidence(demo_settings):
    fake = [{"summary": "Trust me.", "url": "https://invented.example/x"}]
    findings = panel(demo_settings, searches_then_judges(evidence=fake))
    assert findings[0]["evidence"] == []
    assert findings[0]["confidence"] == UNSOURCED_CONFIDENCE_CAP


def test_an_agent_must_search_before_it_judges(demo_settings):
    def script(messages):
        last = json.loads(messages[-1]["content"]) if messages[-1]["role"] == "tool" else {}
        if "Search the news" in str(last.get("error")):
            return completion(call("search_news", {"query": "Hamburg strike"}))
        return completion(call("record_judgments", {"judgments": [judgment()]}))
    assert len(panel(demo_settings, script)) == 3


def test_searches_are_capped(demo_settings):
    seen = []

    def script(messages):
        if messages[-1]["role"] == "tool" and "No searches left" in messages[-1]["content"]:
            return completion(call("record_judgments", {"judgments": [judgment()]}))
        return completion(call("search_news", {"query": "one more"}))

    def search(request):
        seen.append(request)
        return httpx2.Response(200, json={"results": []})

    panel(demo_settings, script, search)
    assert len(seen) == 3 * demo_settings.searches_per_agent


@pytest.mark.parametrize("response", [
    httpx2.Response(429, json={"detail": "limit"}),
    # Over its keyless limit Tavily explains itself in prose.
    httpx2.Response(200, json={"message": "Sign up for a free key."}),
    httpx2.Response(200, text="Sign up for a free key."),
])
def test_no_search_is_a_failure_not_an_all_clear(demo_settings, response):
    with pytest.raises(SearchUnavailable) as failure:
        panel(demo_settings, searches_then_judges(is_material=False), lambda _: response)
    assert "TAVILY_API_KEY" in explain(failure.value)
