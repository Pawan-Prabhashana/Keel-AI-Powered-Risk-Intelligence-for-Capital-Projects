"""The agents through the real Anthropic SDK, against replies in the wire format.

test_agents.py replaces the client. Here only the network is replaced, so the
SDK's own request building and response parsing are exercised.
"""

import asyncio
import json

import anthropic
import httpx2

from agents.assistant import Assistant
from agents.panel import RiskPanel
from tests.test_agents import SHIPMENT, judgment

USAGE = {"input_tokens": 50, "output_tokens": 10}


def client(handler):
    return anthropic.AsyncAnthropic(
        api_key="test", max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))


def message(content, stop_reason):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-test",
            "content": content, "stop_reason": stop_reason, "stop_sequence": None, "usage": USAGE}


def sse(blocks, stop_reason):
    """A streamed message: thinking, text and tool blocks as the API sends them."""
    start = {**message([], None), "usage": {"input_tokens": 50, "output_tokens": 1}}
    events = [{"type": "message_start", "message": start}]
    for i, block in enumerate(blocks):
        kind = block["type"]
        opening = {"text": {"type": "text", "text": ""},
                   "thinking": {"type": "thinking", "thinking": "", "signature": ""},
                   "tool_use": {**block, "input": {}}}[kind]
        deltas = {
            "text": lambda b: [{"type": "text_delta", "text": b["text"]}],
            "thinking": lambda b: [{"type": "thinking_delta", "thinking": b["thinking"]},
                                   {"type": "signature_delta", "signature": "sig"}],
            "tool_use": lambda b: [{"type": "input_json_delta",
                                    "partial_json": json.dumps(b["input"])}],
        }[kind](block)
        events.append({"type": "content_block_start", "index": i, "content_block": opening})
        events += [{"type": "content_block_delta", "index": i, "delta": d} for d in deltas]
        events.append({"type": "content_block_stop", "index": i})
    events += [{"type": "message_delta", "usage": {"output_tokens": 10},
                "delta": {"stop_reason": stop_reason, "stop_sequence": None}},
               {"type": "message_stop"}]
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body)


def test_the_assistant_loop_over_the_wire(demo_settings):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return sse([{"type": "thinking", "thinking": "I need data."},
                        {"type": "tool_use", "id": "toolu_1", "name": "get_escalations",
                         "input": {"limit": 3}}], "tool_use")
        return sse([{"type": "text", "text": "Three findings are waiting."}], "end_turn")

    async def run():
        assistant = Assistant(demo_settings, client(handler))
        return [e async for e in assistant.stream("What is waiting?", [])]

    events = asyncio.run(run())
    assert [e["type"] for e in events] == ["tool", "text", "done"]
    assert events[-1]["answer"] == "Three findings are waiting."

    # Thinking has to be sent back unchanged or the API rejects the next turn.
    _, assistant_turn, tool_turn = requests[1]["messages"]
    assert assistant_turn["content"][0] == {
        "type": "thinking", "thinking": "I need data.", "signature": "sig"}
    assert tool_turn["content"][0]["tool_use_id"] == "toolu_1"
    assert "waiting" in json.loads(tool_turn["content"][0]["content"])
    assert {"temperature", "tool_choice"}.isdisjoint(requests[0])


def test_the_panel_reads_real_search_blocks(demo_settings):
    def handler(request):
        body = json.loads(request.content)
        names = {t["name"] for t in body["tools"]}
        if "record_reviews" in names:
            return httpx2.Response(200, json=message([
                {"type": "tool_use", "id": "toolu_2", "name": "record_reviews",
                 "input": {"reviews": []}}], "tool_use"))
        search = next(t for t in body["tools"] if t["name"] == "web_search")
        assert search == {"type": "web_search_20250305", "name": "web_search", "max_uses": 4}
        return httpx2.Response(200, json=message([
            {"type": "server_tool_use", "id": "srv_1", "name": "web_search",
             "input": {"query": "hamburg strike"}},
            {"type": "web_search_tool_result", "tool_use_id": "srv_1", "content": [
                {"type": "web_search_result", "url": "https://real.example/a", "title": "Strike",
                 "encrypted_content": "x", "page_age": "2 days"}]},
            {"type": "tool_use", "id": "toolu_1", "name": "record_judgments",
             "input": {"judgments": [judgment()]}}], "tool_use"))

    findings = RiskPanel(demo_settings, client(handler))([SHIPMENT])
    assert len(findings) == 3
    assert all(f["evidence"][0]["source"] == "https://real.example/a" for f in findings)


def test_a_failed_search_is_not_a_crash(demo_settings):
    def handler(request):
        names = {t["name"] for t in json.loads(request.content)["tools"]}
        assert "record_reviews" not in names
        return httpx2.Response(200, json=message([
            {"type": "server_tool_use", "id": "srv_1", "name": "web_search",
             "input": {"query": "x"}},
            {"type": "web_search_tool_result", "tool_use_id": "srv_1", "content": {
                "type": "web_search_tool_result_error", "error_code": "unavailable"}},
            {"type": "tool_use", "id": "toolu_1", "name": "record_judgments",
             "input": {"judgments": [judgment(is_material=False)]}}], "tool_use"))

    findings = RiskPanel(demo_settings, client(handler))([SHIPMENT])
    assert [f["evidence"] for f in findings] == [[], [], []]


def test_a_rejected_key_is_explained(demo_settings):
    def handler(_):
        return httpx2.Response(401, json={"type": "error", "error": {
            "type": "authentication_error", "message": "invalid x-api-key"}})

    async def run():
        return [e async for e in Assistant(demo_settings, client(handler)).stream("Hi", [])]

    assert asyncio.run(run())[-1]["message"].startswith("Anthropic rejected the API key")
