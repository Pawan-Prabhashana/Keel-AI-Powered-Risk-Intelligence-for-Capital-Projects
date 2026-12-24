"""Smoke tests for the Phase 1 repository layer.

Builds a throwaway SQLite database from schema_sqlite.sql, exercises
create/get/list on every repository, and checks the demo seed lands the
history later phases expect.

    pytest tests/test_repositories.py -v
"""

import os
import sqlite3

import pytest

from repositories import (
    CorrelationRepo,
    FeedbackRepo,
    FindingsRepo,
    ReasoningRepo,
    RunsRepo,
)
from seed_demo import SHIP_1, SHIP_2, seed_demo_history

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(BACKEND_DIR, "sql", "schema_sqlite.sql")

AGENT_MEMORY_TABLES = [
    "monitor_run",
    "finding_history",
    "reasoning_trace",
    "human_feedback",
    "correlation_group",
    "correlation_member",
]


@pytest.fixture
def db_path(tmp_path):
    """A temp database with the full schema applied (no sample data)."""
    path = str(tmp_path / "keel_test.db")
    conn = sqlite3.connect(path)
    with open(SCHEMA, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def repos(db_path):
    """All five repositories pointed at the temp database."""
    return {
        "runs": RunsRepo(db_path),
        "findings": FindingsRepo(db_path),
        "reasoning": ReasoningRepo(db_path),
        "feedback": FeedbackRepo(db_path),
        "correlation": CorrelationRepo(db_path),
    }


def _table_counts(db_path):
    """Returns {table: row_count} for the agent-memory tables."""
    conn = sqlite3.connect(db_path)
    try:
        return {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in AGENT_MEMORY_TABLES
        }
    finally:
        conn.close()


# -- schema -----------------------------------------------------------------


def test_schema_creates_agent_memory_tables(db_path):
    conn = sqlite3.connect(db_path)
    try:
        names = {
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        indexes = {
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
    finally:
        conn.close()

    assert set(AGENT_MEMORY_TABLES).issubset(names)
    assert "idx_finding_history_shipment" in indexes
    assert "idx_reasoning_trace_finding" in indexes
    assert "idx_correlation_member_group" in indexes


# -- runs -------------------------------------------------------------------


def test_runs_repo_create_get_list_finish(repos):
    runs = repos["runs"]

    run_id = runs.create(shipments_checked=3, notes="smoke run")
    assert isinstance(run_id, int) and run_id > 0

    run = runs.get(run_id)
    assert run["status"] == "running"
    assert run["shipments_checked"] == 3
    assert run["finished_at"] is None
    assert run["created_at"]

    runs.create(shipments_checked=1, status="failed", notes="second run")
    assert runs.count() == 2
    assert len(runs.list()) == 2
    assert len(runs.list(status="failed")) == 1

    assert runs.finish(run_id, status="complete", items_promoted=2) == 1
    finished = runs.get(run_id)
    assert finished["status"] == "complete"
    assert finished["items_promoted"] == 2
    assert finished["finished_at"] is not None
    # COALESCE keeps fields that were not passed to finish().
    assert finished["shipments_checked"] == 3

    assert runs.get(9999) is None
    with pytest.raises(ValueError):
        runs.create(status="bogus")


# -- findings ---------------------------------------------------------------


def test_findings_repo_create_get_list(repos):
    runs, findings = repos["runs"], repos["findings"]
    run_id = runs.create(shipments_checked=2)

    material_id = findings.create(
        shipment_id=SHIP_1,
        risk_domain="logistics",
        severity=72,
        confidence=81,
        verdict_text="Port strike exceeds remaining float.",
        is_material=1,
        status="escalated",
        monitor_run_id=run_id,
    )
    findings.create(
        shipment_id=SHIP_1, risk_domain="schedule", severity=20, confidence=60,
        verdict_text="Baseline.", monitor_run_id=run_id,
    )
    findings.create(
        shipment_id=SHIP_2, risk_domain="tariff", severity=35, confidence=55,
        verdict_text="Duty consultation opened.", monitor_run_id=run_id,
    )

    finding = findings.get(material_id)
    assert finding["shipment_id"] == SHIP_1
    assert finding["is_material"] == 1
    assert finding["status"] == "escalated"
    assert finding["monitor_run_id"] == run_id

    assert findings.count() == 3
    assert findings.count(shipment_id=SHIP_1) == 2
    assert len(findings.list_for_shipment(SHIP_1)) == 2
    assert len(findings.list_for_run(run_id)) == 3
    assert len(findings.list(risk_domain="tariff")) == 1
    assert len(findings.list(is_material=1)) == 1
    assert len(findings.list(min_severity=50)) == 1
    assert findings.distinct_shipments() == sorted([SHIP_1, SHIP_2])

    assert findings.update_status(material_id, "auto_resolved") == 1
    assert findings.get(material_id)["status"] == "auto_resolved"

    assert findings.get(9999) is None
    with pytest.raises(ValueError):
        findings.create(SHIP_1, "not_a_domain", 10, 10)
    with pytest.raises(ValueError):
        findings.create(SHIP_1, "schedule", 150, 10)


# -- reasoning --------------------------------------------------------------


def test_reasoning_repo_create_get_list(repos):
    findings, reasoning = repos["findings"], repos["reasoning"]
    finding_id = findings.create(SHIP_1, "logistics", 60, 70, "Verdict.")

    step_id = reasoning.create(
        finding_id=finding_id,
        step_index=0,
        stage="tool_selected",
        content="Pulled the schedule comparison.",
        tool_used="EquipmentSchedulePlugin.get_schedule_comparison",
        confidence_at_step=55,
    )
    step = reasoning.get(step_id)
    assert step["stage"] == "tool_selected"
    assert step["confidence_at_step"] == 55

    ids = reasoning.create_many(
        finding_id,
        [
            {"stage": "evidence_found", "content": "Strike confirmed.",
             "tool_used": "WebSearchPlugin.search_news", "confidence_at_step": 78},
            {"stage": "materiality_judged", "content": "Exceeds float.",
             "confidence_at_step": 81},
        ],
    )
    assert len(ids) == 2

    trace = reasoning.list_for_finding(finding_id)
    assert len(trace) == 3
    assert [s["step_index"] for s in trace] == [0, 1, 2]
    assert reasoning.count(finding_id=finding_id) == 3
    assert len(reasoning.list(stage="evidence_found")) == 1

    assert reasoning.get(9999) is None
    # step_index is unique per finding.
    with pytest.raises(sqlite3.IntegrityError):
        reasoning.create(finding_id, 0, "tool_selected")


# -- feedback ---------------------------------------------------------------


def test_feedback_repo_create_get_list(repos):
    findings, feedback = repos["findings"], repos["feedback"]
    escalated_id = findings.create(
        SHIP_1, "logistics", 72, 81, "Strike.", is_material=1, status="escalated"
    )
    other_id = findings.create(SHIP_2, "political", 40, 58, "Noise.")

    feedback_id = feedback.create(
        finding_id=escalated_id,
        decision="overridden",
        reviewer_note="Rerouted via Bremerhaven.",
        corrected_is_material=0,
    )
    row = feedback.get(feedback_id)
    assert row["decision"] == "overridden"
    assert row["corrected_is_material"] == 0

    feedback.create(other_id, "dismissed", reviewer_note="Background noise.")

    assert feedback.count() == 2
    assert feedback.count(decision="dismissed") == 1
    assert len(feedback.list_for_finding(escalated_id)) == 1
    assert len(feedback.list(shipment_id=SHIP_2)) == 1
    assert feedback.latest_for_finding(escalated_id)["id"] == feedback_id

    assert feedback.get(9999) is None
    with pytest.raises(ValueError):
        feedback.create(escalated_id, "maybe")


# -- correlation ------------------------------------------------------------


def test_correlation_repo_create_get_list(repos):
    findings, correlation = repos["findings"], repos["correlation"]
    a = findings.create(SHIP_1, "logistics", 72, 81, "Hamburg strike.", is_material=1)
    b = findings.create(SHIP_2, "logistics", 68, 78, "Same strike.", is_material=1)
    c = findings.create(SHIP_1, "logistics", 45, 66, "Earlier backlog.")

    group_id = correlation.create_group("shared_port", "Port of Hamburg")
    member_ids = correlation.add_members(group_id, [a, b, c])
    assert len(member_ids) == 3

    group = correlation.get_group(group_id)
    assert group["cause_type"] == "shared_port"
    assert group["cause_label"] == "Port of Hamburg"

    stats = correlation.refresh_stats(group_id)
    assert stats == {"shipment_count": 2, "max_severity": 72}
    refreshed = correlation.get_group(group_id)
    assert refreshed["shipment_count"] == 2
    assert refreshed["max_severity"] == 72

    members = correlation.list_members(group_id)
    assert len(members) == 3
    assert members[0]["severity"] == 72  # most severe first
    assert {m["shipment_id"] for m in members} == {SHIP_1, SHIP_2}

    assert correlation.count_groups() == 1
    assert correlation.count_members(group_id) == 3
    assert len(correlation.list_groups(cause_type="shared_port")) == 1
    assert len(correlation.list_groups_for_finding(a)) == 1

    assert correlation.remove_member(group_id, c) == 1
    assert correlation.count_members(group_id) == 2

    assert correlation.get_group(9999) is None
    with pytest.raises(ValueError):
        correlation.create_group("shared_weather", "Typhoon")
    # The same finding cannot be added to a group twice.
    with pytest.raises(sqlite3.IntegrityError):
        correlation.add_member(group_id, a)


# -- cross-repo / seed ------------------------------------------------------


def test_foreign_keys_are_enforced(repos):
    with pytest.raises(sqlite3.IntegrityError):
        repos["reasoning"].create(finding_id=9999, step_index=0, stage="tool_selected")
    with pytest.raises(sqlite3.IntegrityError):
        repos["feedback"].create(finding_id=9999, decision="approved")


def test_seed_demo_history_builds_the_demo_story(db_path):
    counts = seed_demo_history(db_path=db_path)

    assert counts["monitor_run"] == 6
    assert counts["finding_history"] == 19
    assert counts["reasoning_trace"] > 40
    assert counts["human_feedback"] == 3
    assert counts["correlation_group"] == 2
    assert counts["correlation_member"] == 9
    assert counts == _table_counts(db_path)

    findings = FindingsRepo(db_path)
    correlation = CorrelationRepo(db_path)
    reasoning = ReasoningRepo(db_path)

    # Three shipments, each with repeated findings over several weeks.
    shipments = findings.distinct_shipments()
    assert len(shipments) == 3
    for shipment_id in shipments:
        assert findings.count(shipment_id=shipment_id) >= 4

    # One shipment slips twice (two material schedule findings).
    slips = findings.list(shipment_id=SHIP_1, risk_domain="schedule", is_material=1)
    assert len(slips) == 2
    assert slips[0]["severity"] > slips[1]["severity"]  # newest first, worse

    # The shared-port situation spans more than one shipment.
    port_groups = correlation.list_groups(cause_type="shared_port")
    assert len(port_groups) == 1
    assert port_groups[0]["shipment_count"] >= 2
    members = correlation.list_members(port_groups[0]["id"])
    assert len({m["shipment_id"] for m in members}) >= 2

    # Every finding carries a reasoning trace.
    for finding in findings.list(limit=100):
        assert reasoning.count(finding_id=finding["id"]) >= 1

    # Re-seeding is idempotent, not additive.
    assert seed_demo_history(db_path=db_path) == counts


def test_seed_demo_history_accepts_a_borrowed_connection(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        counts = seed_demo_history(conn=conn)
        conn.commit()
    finally:
        conn.close()

    assert counts["finding_history"] == 19
    assert _table_counts(db_path)["finding_history"] == 19
