"""The assistant and the risk panel, against a scripted model."""

import asyncio

import anthropic
import httpx2
import pytest

from agents.assistant import Assistant
from agents.panel import UNSOURCED_CONFIDENCE_CAP, RiskPanel
from agents.tools import Toolbox, rounded
from tests.conftest import NOW
from tests.fakes import FakeAnthropic, reply, search_results, text, tool_use


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr("services.forecasting.today", lambda: NOW.date().isoformat())
    monkeypatch.setattr("agents.tools.today", lambda: NOW.date().isoformat())


def ask(settings, question, client=None, history=()):
    async def collect():
        assistant = Assistant(settings, client)
        return [event async for event in assistant.stream(question, list(history))]
    return asyncio.run(collect())


# -- tools ------------------------------------------------------------------


def test_every_tool_schema_is_valid_for_the_api(demo_settings):
    for schema in Toolbox(demo_settings.db_path).schemas():
        assert set(schema) == {"name", "description", "input_schema"}
        assert schema["input_schema"]["type"] == "object"


def test_bad_tool_input_comes_back_as_an_error(demo_settings):
    box = Toolbox(demo_settings.db_path)
    assert "budget_usd" in box.call("plan_budget", {"budget_usd": -5})["error"]
    assert "KL-1001" in box.call("get_shipment", {"shipment_id": "nope"})["active_shipments"]
    assert "error" in box.call("delete_everything", {})


def test_simulated_figures_are_rounded_and_prices_are_not():
    assert rounded({"expected_delay_cost_usd": 783261.5, "p_miss": 0.9721,
                    "expected_days_late": 27.97, "options": [{"cost": 85750.0}]}) == {
        "expected_delay_cost_usd": 783000, "p_miss": 0.97, "expected_days_late": 28,
        "options": [{"cost": 85750.0}]}
    assert rounded({"p_miss": 0.9991, "saving": 1234.5}) == {"p_miss": 0.99, "saving": 1200}


# -- assistant --------------------------------------------------------------


def test_the_assistant_uses_tools_and_checks_its_figures(demo_settings):
    client = FakeAnthropic([
        reply(text("Let me look."), tool_use("get_shipment", {"shipment_id": "KL-1001"})),
        reply(text("KL-1001 is worth USD 1,180,000 and will be 999 days late.")),
    ])
    events = ask(demo_settings, "How is KL-1001?", client)
    kinds = [e["type"] for e in events]
    assert kinds.index("reset") < kinds.index("tool") < kinds.index("done")
    done = events[-1]
    assert done["grounding"] == {"checked": 2, "supported": 1, "unsupported": ["999"]}
    assert done["tools"] == [{"name": "get_shipment", "input": {"shipment_id": "KL-1001"}}]
    assert done["input_tokens"] == 200

    followup = client.requests[1]["messages"]
    assert followup[-1]["content"][0]["type"] == "tool_result"
    assert not followup[-1]["content"][0]["is_error"]


def test_the_assistant_stops_after_too_many_rounds(demo_settings):
    client = FakeAnthropic(lambda _: reply(tool_use("get_portfolio", {})))
    events = ask(demo_settings, "Loop", client)
    assert events[-1]["type"] == "error"
    assert "tool_choice" not in client.requests[-2]
    assert client.requests[-1]["tool_choice"] == {"type": "none"}


def test_history_always_starts_with_the_user(demo_settings):
    client = FakeAnthropic([reply(text("Hello."))])
    ask(demo_settings, "Hi", client, history=[
        {"role": "assistant", "content": "orphan"}, {"role": "user", "content": "a"},
        {"role": "assistant", "content": "b"}])
    assert [m["role"] for m in client.requests[0]["messages"]] == ["user", "assistant", "user"]


def test_provider_errors_are_explained(demo_settings):
    request = httpx2.Request("POST", "https://api.anthropic.com")
    error = anthropic.AuthenticationError(
        "bad key", response=httpx2.Response(401, request=request), body=None)
    events = ask(demo_settings, "Hi", FakeAnthropic([error]))
    assert events == [{"type": "error",
                       "message": "Anthropic rejected the API key. Check ANTHROPIC_API_KEY."}]


@pytest.mark.parametrize("question, tool", [
    ("Which shipments are most at risk?", "get_portfolio"),
    ("Why is KL-1001 late?", "get_shipment"),
    ("What can we do about KL-1002?", "compare_mitigations"),
    ("How should we spend a budget of $300k?", "plan_budget"),
    ("What is waiting for review?", "get_escalations"),
    ("Which supplier is the least reliable?", "get_suppliers"),
    ("Has a port strike happened before?", "search_findings"),
])
def test_offline_answers_are_useful_and_fully_grounded(demo_settings, question, tool):
    done = ask(demo_settings, question)[-1]
    assert done["model"] == "offline"
    assert [t["name"] for t in done["tools"]] == [tool]
    assert done["grounding"]["checked"] > 0
    assert done["grounding"]["unsupported"] == []


def test_offline_admits_what_it_cannot_do(demo_settings):
    done = ask(demo_settings, "Tell me a joke")[-1]
    assert "without a language model" in done["answer"] and done["tools"] == []


# -- risk panel -------------------------------------------------------------

FORECAST = {"needed_on": "2027-02-20", "forecast_on": "2027-02-27", "as_of": "2026-12-24"}
SHIPMENT = {
    "id": "KL-1001", "equipment": "Transformer", "supplier_city": "Nuremberg",
    "supplier_country": "Germany", "mode": "ocean", "origin_port": "Hamburg",
    "origin_country": "Germany", "destination_port": "Colombo",
    "destination_country": "Sri Lanka", "forecast": FORECAST,
}


def judgment(**overrides):
    return {"shipment_id": "KL-1001", "severity": 70, "confidence": 80, "is_material": True,
            "verdict": "Strike at Hamburg.", "why_material": "Slot lost.",
            "evidence": [{"summary": "Union statement.", "url": "https://real.example/a"}],
            **overrides}


def panel(settings, judgments, confidence=80, first=None):
    """Every specialist gives the same answer; the sceptic answers `confidence`."""
    def script(request):
        names = {t["name"] for t in request["tools"]}
        if "record_reviews" in names:
            return reply(tool_use("record_reviews", {"reviews": [
                {"shipment_id": "KL-1001", "risk_domain": d, "confidence": confidence,
                 "objection": "The sources are a month old."}
                for d in ("political", "tariff", "logistics")]}))
        if first is not None and len(request["messages"]) == 1:
            return first
        return reply(search_results("https://real.example/a"),
                     tool_use("record_judgments", {"judgments": judgments}))
    client = FakeAnthropic(script)
    return RiskPanel(settings, client)([SHIPMENT]), client


def test_specialists_cover_every_domain(demo_settings):
    findings, _ = panel(demo_settings, [judgment()])
    assert {f["risk_domain"] for f in findings} == {"political", "tariff", "logistics"}
    assert findings[0]["evidence"][0]["source"] == "https://real.example/a"
    assert findings[0]["confidence"] == 80


def test_invented_sources_are_dropped_and_cost_confidence(demo_settings):
    fake = [{"summary": "Trust me.", "url": "https://invented.example/x"}]
    findings, _ = panel(demo_settings, [judgment(evidence=fake)])
    assert findings[0]["evidence"] == []
    assert findings[0]["confidence"] == UNSOURCED_CONFIDENCE_CAP
    assert "No source could be verified" in findings[0]["verdict_text"]


def test_unknown_shipments_are_dropped(demo_settings):
    findings, _ = panel(demo_settings, [judgment(shipment_id="KL-9999")])
    assert findings == []


def test_the_sceptic_can_lower_confidence_but_not_raise_it(demo_settings):
    lowered, _ = panel(demo_settings, [judgment()], confidence=45)
    assert lowered[0]["confidence"] == 45
    assert lowered[0]["evidence"][-1]["tool"] == "sceptic"
    raised, _ = panel(demo_settings, [judgment()], confidence=99)
    assert raised[0]["confidence"] == 80


def test_an_agent_that_forgets_to_record_is_reminded(demo_settings):
    findings, client = panel(demo_settings, [judgment(is_material=False)],
                             first=reply(text("All looks fine.")))
    assert len(findings) == 3
    assert any(r["messages"][-1]["content"] == "Call record_judgments now."
               for r in client.requests)


def test_invalid_judgments_are_sent_back(demo_settings):
    bad = reply(tool_use("record_judgments", {"judgments": [judgment(severity=400)]}))
    findings, client = panel(demo_settings, [judgment(is_material=False)], first=bad)
    assert len(findings) == 3
    assert any(isinstance(r["messages"][-1]["content"], list)
               and r["messages"][-1]["content"][0].get("is_error") for r in client.requests)


def test_a_total_outage_fails_the_pass(demo_settings):
    error = anthropic.APIConnectionError(
        request=httpx2.Request("POST", "https://api.anthropic.com"))
    with pytest.raises(anthropic.APIConnectionError):
        RiskPanel(demo_settings, FakeAnthropic(lambda _: error))([SHIPMENT])
