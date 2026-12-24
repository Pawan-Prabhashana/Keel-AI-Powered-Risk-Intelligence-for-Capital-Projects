"""Monitoring passes, the demo replay and the review queue."""

import sqlite3
from datetime import date

import pytest

from demo.scenario import SHIPMENTS
from repositories import FindingsRepo, PortfolioRepo
from services import monitor as monitor_module
from services.forecasting import ForecastService
from services.memory_service import MemoryService
from services.monitor import MonitorService, PassInProgress, schedule_judgment
from tests.conftest import NOW
from utils.db import SCHEMA_VERSION, connect, ensure_database


@pytest.fixture
def demo_copy(demo_settings, tmp_path):
    """A private, writable copy of the demo database."""
    path = tmp_path / "copy.db"
    source, copy = sqlite3.connect(demo_settings.db_path), sqlite3.connect(path)
    source.backup(copy)
    source.close()
    copy.close()
    return demo_settings.model_copy(update={"db_path": path})


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr("services.forecasting.today", lambda: NOW.date().isoformat())
    monkeypatch.setattr(monitor_module, "today", lambda: NOW.date().isoformat())


def test_the_demo_tells_its_story(demo_settings):
    memory = MemoryService(str(demo_settings.db_path))
    assert len(ForecastService(demo_settings.db_path).summaries()) == len(SHIPMENTS)
    assert all(r["status"] == "complete" for r in memory.list_runs())

    clusters = {g["cause_label"]: g["shipment_ids"] for g in memory.get_correlation_groups()}
    assert clusters["Port of Hamburg"] == ["KL-1001", "KL-1002", "KL-1003"]

    queue = memory.get_open_escalations()
    assert ("KL-1003", "logistics", "NEW_EVIDENCE_AFTER_OVERRIDE") in {
        (e["shipment_id"], e["risk_domain"], e["reason_code"]) for e in queue}
    assert ("KL-1012", "political") not in {(e["shipment_id"], e["risk_domain"]) for e in queue}


def test_every_finding_explains_itself(demo_settings):
    memory = MemoryService(str(demo_settings.db_path))
    for finding in memory.findings.list(limit=500):
        steps = memory.get_finding_reasoning(finding["id"])
        assert steps[0]["stage"] == "triage"
        assert "decision" in {s["stage"] for s in steps}
        if finding["risk_domain"] == "schedule":
            assert {s["origin"] for s in steps} == {"system"}


def test_past_passes_only_saw_what_was_known(demo_settings):
    repo = PortfolioRepo(str(demo_settings.db_path))
    early = repo.milestones("KL-1002", as_of="2026-11-01")[-1]["forecast_on"]
    late = repo.milestones("KL-1002", as_of="2026-12-24")[-1]["forecast_on"]
    assert (date.fromisoformat(late) - date.fromisoformat(early)).days == 23


def test_deciding_removes_an_item_from_the_queue(demo_copy):
    memory = MemoryService(str(demo_copy.db_path))
    first = memory.get_open_escalations()[0]
    memory.record_feedback(first["finding_id"], "approved")
    assert first["finding_id"] not in {e["finding_id"] for e in memory.get_open_escalations()}


def test_a_confirmed_risk_stays_off_the_queue_next_pass(demo_copy):
    memory = MemoryService(str(demo_copy.db_path))
    item = next(e for e in memory.get_open_escalations() if e["risk_domain"] == "schedule")
    memory.record_feedback(item["finding_id"], "approved")
    MonitorService(demo_copy).run()
    assert (item["shipment_id"], "schedule") not in {
        (e["shipment_id"], e["risk_domain"]) for e in memory.get_open_escalations()}


def test_a_pass_without_agents_keeps_earlier_web_findings(demo_copy):
    memory = MemoryService(str(demo_copy.db_path))
    before = {e["finding_id"] for e in memory.get_open_escalations()
              if e["risk_domain"] == "logistics"}
    MonitorService(demo_copy).run()
    assert before and before <= {e["finding_id"] for e in memory.get_open_escalations()}


def test_setting_a_risk_aside_changes_the_forecast(demo_copy):
    forecaster, memory = ForecastService(demo_copy.db_path), MemoryService(str(demo_copy.db_path))
    before = forecaster.summaries()["KL-1003"]["expected_days_late"]
    finding = next(f for f in memory.findings.list_current(shipment_id="KL-1003")
                   if f["risk_domain"] == "logistics")
    memory.record_feedback(finding["id"], "overridden")
    assert forecaster.summaries()["KL-1003"]["expected_days_late"] < before - 3


def test_the_panel_sees_the_costliest_shipments_first(demo_copy):
    seen = []

    def panel(shipments):
        seen.extend(shipments)
        return [{"shipment_id": shipments[0]["id"], "risk_domain": "logistics", "severity": 70,
                 "confidence": 60, "is_material": 1, "verdict_text": "Strike.",
                 "source": "agent", "evidence": []}]

    run_id = MonitorService(demo_copy, panel=panel).run()
    costs = [s["forecast"]["expected_cost"] for s in seen]
    assert len(seen) == demo_copy.agent_shipments_per_pass and costs == sorted(costs)[::-1]
    stored = FindingsRepo(str(demo_copy.db_path)).list_for_run(run_id)
    assert any(f["risk_domain"] == "logistics" and f["status"] == "escalated" for f in stored)


def test_only_one_pass_at_a_time(demo_copy):
    monitor = MonitorService(demo_copy)
    run_id = monitor.begin()
    with pytest.raises(PassInProgress):
        MonitorService(demo_copy).begin()
    monitor.execute(run_id)
    MonitorService(demo_copy).run()


def test_a_pass_survives_the_web_agents_failing(demo_copy):
    def broken(_):
        raise ValueError("search is down")

    monitor = MonitorService(demo_copy, panel=broken)
    run = monitor.memory.get_run(monitor.run())
    assert run["status"] == "complete" and run["shipments_checked"] == len(SHIPMENTS)
    assert run["notes"].startswith("Forecast only: the web agents failed.")


def test_a_failed_pass_is_marked_and_frees_the_slot(demo_copy, monkeypatch):
    monitor = MonitorService(demo_copy)

    def explode(*_):
        raise RuntimeError("disk full")

    monkeypatch.setattr(monitor.forecaster, "summaries", explode)
    with pytest.raises(RuntimeError):
        monitor.run()
    assert monitor.memory.list_runs(limit=1)[0]["status"] == "failed"
    MonitorService(demo_copy).run()


def test_interrupted_runs_are_closed_on_startup(demo_copy):
    memory = MemoryService(str(demo_copy.db_path))
    run_id = memory.start_run()
    assert MonitorService(demo_copy).recover() == 1
    assert memory.get_run(run_id)["status"] == "failed"


def test_a_coin_flip_forecast_is_the_least_confident():
    def confidence(p):
        return schedule_judgment(
            {"shipment_id": "X", "p_miss": p, "expected_days_late": 5, "variance_days": 0,
             "needed_on": "2027-01-01", "forecast_on": "2027-01-01", "p80_on": "2027-01-09",
             "expected_cost": 1000.0},
            [], {"p_late": 0.1, "out_of_range": [], "contributions": [{"label": "x"}]},
        )["confidence"]
    assert confidence(0.5) < confidence(0.8) < confidence(0.98)


def test_an_older_database_is_kept_not_overwritten(tmp_path):
    path = tmp_path / "keel.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE dim_project (id INTEGER)")
    old.close()
    assert ensure_database(str(path)) is True
    assert list(tmp_path.glob("keel.v0-*.bak"))
    assert connect(str(path)).execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert ensure_database(str(path)) is False
