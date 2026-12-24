"""Tests for Phase 7 cross-shipment correlation.

The claims being pinned down:

  * Shipments sharing a port and both showing related risk in the same run
    become one group, with a headline built from their real data.
  * The relevance rule holds: a shared port does not correlate a tariff
    question with a port strike.
  * Re-analysing a run rewrites its groups rather than piling them up.
  * Correlation is ADDITIVE: it raises queue position and never changes a
    finding's action - an auto-resolved finding stays auto-resolved.
  * MIN_GROUP_SIZE holds: one shipment on a port is not a pattern.

    pytest tests/test_correlation_engine.py -v
"""

import os
import sqlite3

import pytest

from repositories import CorrelationRepo, FindingsRepo
from services.correlation_engine import (
    CAUSE_SHARED_COUNTRY,
    CAUSE_SHARED_PORT,
    CAUSE_SHARED_SUPPLIER,
    CORRELATION_PRIORITY_BOOST,
    MIN_GROUP_SIZE,
    MIN_MEMBER_SEVERITY,
    RELEVANT_DOMAINS,
    CorrelationEngine,
)
from services.memory_service import MemoryService
from services.reasoning_recorder import CORRELATION

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(BACKEND_DIR, "sql", "schema_sqlite.sql")
SAMPLE_DATA = os.path.join(BACKEND_DIR, "sql", "create_data.sql")

# From the sample data: 123456 and 123457 both load at Hamburg, 123458 at
# Wilhelmshaven. All three come from Company A.
HAMBURG_A = "123456"
HAMBURG_B = "123457"
WILHELMSHAVEN = "123458"


@pytest.fixture
def db_path(tmp_path):
    """A temp database with the schema and the equipment sample data."""
    path = str(tmp_path / "keel_correlation_test.db")
    conn = sqlite3.connect(path)
    with open(SCHEMA, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    with open(SAMPLE_DATA, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def memory(db_path):
    return MemoryService(db_path)


@pytest.fixture
def engine(db_path):
    return CorrelationEngine(db_path)


def record(memory, run_id, shipment_id, domain, severity, status="escalated",
           priority=60):
    """Records one finding in a run."""
    return memory.record_finding(
        run_id, shipment_id, domain, severity, 70,
        f"{domain} finding for {shipment_id}.",
        is_material=1 if severity >= 60 else 0,
        status=status,
        escalation_reason="TEST",
        escalation_rationale="Test finding.",
        escalation_priority=priority,
    )


# -- attributes -------------------------------------------------------------


def test_shipment_attributes_come_from_the_schedule_tables(engine):
    attributes = engine.shipment_attributes()

    assert attributes[HAMBURG_A]["origin_port"] == "Hamburg"
    assert attributes[HAMBURG_B]["origin_port"] == "Hamburg"
    assert attributes[WILHELMSHAVEN]["origin_port"] == "Wilhelmshaven"
    assert attributes[HAMBURG_A]["origin_country"] == "Germany"
    assert attributes[HAMBURG_A]["supplier_name"] == "Company A"
    # Both ends of the lane count as ports the route touches.
    assert "Penang Port" in attributes[HAMBURG_A]["ports"]
    assert attributes[HAMBURG_A]["route"] == "Hamburg -> Penang Port"


# -- detection --------------------------------------------------------------


def test_two_shipments_sharing_a_port_become_one_group(memory, engine):
    run_id = memory.start_run()
    a = record(memory, run_id, HAMBURG_A, "logistics", 72)
    b = record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)

    groups = engine.analyze_run(run_id)
    port_groups = [g for g in groups if g["cause_type"] == CAUSE_SHARED_PORT]

    assert len(port_groups) == 1
    group = port_groups[0]
    assert group["cause_label"] == "Port of Hamburg"
    assert group["shipment_count"] == 2
    assert sorted(group["shipment_ids"]) == [HAMBURG_A, HAMBURG_B]
    assert group["severity"] == 72          # max, not sum
    assert group["dominant_domain"] == "logistics"
    assert {m["finding_id"] for m in group["members"]} == {a, b}

    # The headline is built from real member data.
    assert "2 shipments routing through Hamburg" in group["headline"]
    assert HAMBURG_A in group["headline"] and HAMBURG_B in group["headline"]
    assert "severity 72" in group["headline"]


def test_group_severity_is_the_max_not_the_sum(memory, engine):
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 55)
    record(memory, run_id, HAMBURG_B, "logistics", 48)
    memory.finish_run(run_id, shipments_checked=2)

    group = [g for g in engine.analyze_run(run_id)
             if g["cause_type"] == CAUSE_SHARED_PORT][0]
    assert group["severity"] == 55


def test_schedule_and_logistics_both_count_for_a_shared_port(memory, engine):
    """A port problem shows up as disrupted movement OR a slipped date."""
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "schedule", 81)
    record(memory, run_id, HAMBURG_B, "logistics", 62)
    memory.finish_run(run_id, shipments_checked=2)

    group = [g for g in engine.analyze_run(run_id)
             if g["cause_type"] == CAUSE_SHARED_PORT][0]
    assert group["shipment_count"] == 2
    # Tie on counts breaks toward the domain carrying the worst finding.
    assert group["dominant_domain"] == "schedule"


def test_shared_country_groups_political_and_tariff(memory, engine):
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "political", 65)
    record(memory, run_id, WILHELMSHAVEN, "tariff", 58)
    memory.finish_run(run_id, shipments_checked=2)

    groups = [g for g in engine.analyze_run(run_id)
              if g["cause_type"] == CAUSE_SHARED_COUNTRY]
    assert len(groups) == 1
    assert groups[0]["cause_label"] == "Origin country: Germany"
    assert "originating in Germany" in groups[0]["headline"]


def test_shared_supplier_groups_schedule_risk(memory, engine):
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "schedule", 70)
    record(memory, run_id, WILHELMSHAVEN, "schedule", 66)
    memory.finish_run(run_id, shipments_checked=2)

    groups = [g for g in engine.analyze_run(run_id)
              if g["cause_type"] == CAUSE_SHARED_SUPPLIER]
    assert len(groups) == 1
    assert groups[0]["cause_label"] == "Supplier: Company A"
    assert "supplied by Company A" in groups[0]["headline"]


# -- the relevance rule -----------------------------------------------------


def test_unrelated_domains_are_not_grouped_by_a_shared_port(memory, engine):
    """A shared port does not explain a tariff question."""
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 72)
    record(memory, run_id, HAMBURG_B, "tariff", 68)
    memory.finish_run(run_id, shipments_checked=2)

    port_groups = [g for g in engine.analyze_run(run_id)
                   if g["cause_type"] == CAUSE_SHARED_PORT]
    assert port_groups == []


def test_a_shared_supplier_does_not_group_logistics_risk(memory, engine):
    """Supplier problems surface as dates moving, not port congestion."""
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 70)
    record(memory, run_id, WILHELMSHAVEN, "logistics", 66)
    memory.finish_run(run_id, shipments_checked=2)

    supplier_groups = [g for g in engine.analyze_run(run_id)
                       if g["cause_type"] == CAUSE_SHARED_SUPPLIER]
    assert supplier_groups == []


def test_quiet_findings_do_not_join_a_cluster(memory, engine):
    """Below MIN_MEMBER_SEVERITY a shipment is not evidence of a shared cause."""
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 72)
    record(memory, run_id, HAMBURG_B, "logistics", MIN_MEMBER_SEVERITY - 1)
    memory.finish_run(run_id, shipments_checked=2)

    assert [g for g in engine.analyze_run(run_id)
            if g["cause_type"] == CAUSE_SHARED_PORT] == []


def test_relevance_rules_are_declared_for_every_cause(engine):
    for cause_type, domains in RELEVANT_DOMAINS.items():
        assert domains, f"{cause_type} has no relevant domains"


# -- group size -------------------------------------------------------------


def test_a_lone_shipment_on_a_port_makes_no_group(memory, engine):
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 85)
    memory.finish_run(run_id, shipments_checked=1)

    assert MIN_GROUP_SIZE == 2
    assert engine.analyze_run(run_id) == []


def test_two_findings_on_one_shipment_are_not_a_cluster(memory, engine):
    """MIN_GROUP_SIZE counts distinct shipments, not findings."""
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 72)
    record(memory, run_id, HAMBURG_A, "schedule", 68)
    memory.finish_run(run_id, shipments_checked=1)

    assert engine.analyze_run(run_id) == []


def test_an_empty_run_correlates_to_nothing(memory, engine):
    run_id = memory.start_run()
    memory.finish_run(run_id, shipments_checked=0)
    assert engine.analyze_run(run_id) == []


# -- idempotency ------------------------------------------------------------


def test_reanalysing_a_run_does_not_duplicate_groups(memory, engine, db_path):
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 72)
    record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)

    first = engine.analyze_run(run_id)
    second = engine.analyze_run(run_id)
    third = engine.analyze_run(run_id)

    assert len(first) == len(second) == len(third)
    stored = CorrelationRepo(db_path).list_groups_for_run(run_id)
    assert len(stored) == len(first)
    assert CorrelationRepo(db_path).count_members(stored[0]["id"]) == 2


def test_reanalysing_does_not_stack_priority_boosts(memory, engine, db_path):
    run_id = memory.start_run()
    finding_id = record(memory, run_id, HAMBURG_A, "logistics", 72, priority=60)
    record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)

    for _ in range(3):
        engine.analyze_run(run_id)

    finding = FindingsRepo(db_path).get(finding_id)
    assert finding["correlation_boost"] == CORRELATION_PRIORITY_BOOST


def test_reanalysing_does_not_stack_correlation_trace_steps(memory, engine):
    run_id = memory.start_run()
    finding_id = record(memory, run_id, HAMBURG_A, "logistics", 72)
    record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)

    engine.analyze_run(run_id)
    engine.analyze_run(run_id)

    steps = [s for s in memory.get_finding_reasoning(finding_id)
             if s["stage"] == CORRELATION]
    assert len(steps) == 1


def test_dropping_out_of_a_cluster_removes_the_boost(memory, engine, db_path):
    """A shipment that stops being correlated stops being promoted."""
    run_id = memory.start_run()
    finding_id = record(memory, run_id, HAMBURG_A, "logistics", 72)
    partner_id = record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)

    engine.analyze_run(run_id)
    assert FindingsRepo(db_path).get(finding_id)["correlation_boost"] == \
        CORRELATION_PRIORITY_BOOST

    # The partner drops below the relevance threshold, so the cluster is gone.
    FindingsRepo(db_path)._execute(
        "UPDATE finding_history SET severity = 10 WHERE id = ?", (partner_id,)
    )
    engine.analyze_run(run_id)

    assert FindingsRepo(db_path).get(finding_id)["correlation_boost"] == 0


def test_earlier_runs_keep_their_groups(memory, engine, db_path):
    first_run = memory.start_run()
    record(memory, first_run, HAMBURG_A, "logistics", 72)
    record(memory, first_run, HAMBURG_B, "logistics", 64)
    memory.finish_run(first_run, shipments_checked=2)
    engine.analyze_run(first_run)

    second_run = memory.start_run()
    record(memory, second_run, HAMBURG_A, "logistics", 70)
    record(memory, second_run, HAMBURG_B, "logistics", 60)
    memory.finish_run(second_run, shipments_checked=2)
    engine.analyze_run(second_run)

    repo = CorrelationRepo(db_path)
    assert len(repo.list_groups_for_run(first_run)) == 1
    assert len(repo.list_groups_for_run(second_run)) == 1


# -- ADDITIVE ONLY: correlation never changes an action ---------------------


def test_correlation_raises_priority_without_changing_action(memory, engine, db_path):
    run_id = memory.start_run()
    finding_id = record(memory, run_id, HAMBURG_A, "logistics", 72, priority=60)
    record(memory, run_id, HAMBURG_B, "logistics", 64, priority=55)
    memory.finish_run(run_id, shipments_checked=2)

    before = FindingsRepo(db_path).get(finding_id)
    engine.analyze_run(run_id)
    after = FindingsRepo(db_path).get(finding_id)

    # Position moves.
    assert after["correlation_boost"] == CORRELATION_PRIORITY_BOOST
    # The policy's own numbers and the action do not.
    assert after["status"] == before["status"]
    assert after["escalation_priority"] == before["escalation_priority"]
    assert after["escalation_reason"] == before["escalation_reason"]
    assert after["severity"] == before["severity"]
    assert after["is_material"] == before["is_material"]


def test_an_auto_resolved_finding_stays_auto_resolved_when_correlated(
    memory, engine, db_path
):
    """The guarantee that matters: correlation cannot reopen a closed finding."""
    run_id = memory.start_run()
    closed_id = record(
        memory, run_id, HAMBURG_A, "logistics", 72,
        status="auto_resolved", priority=0,
    )
    record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)

    groups = engine.analyze_run(run_id)
    assert groups, "the cluster must exist for this test to mean anything"
    assert closed_id in {m["finding_id"] for m in groups[0]["members"]}

    closed = FindingsRepo(db_path).get(closed_id)
    assert closed["status"] == "auto_resolved"
    assert closed["escalation_priority"] == 0
    # It is boosted for grouping, but it is not in the escalation queue.
    assert closed["correlation_boost"] == CORRELATION_PRIORITY_BOOST
    assert closed_id not in {
        e["finding_id"] for e in memory.get_open_escalations(run_id=run_id)
    }


def test_informational_findings_never_outrank_escalations(memory, engine, db_path):
    """The queue only holds escalations, so a boost cannot jump the band."""
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 72, status="informational",
           priority=49)
    escalated = record(memory, run_id, HAMBURG_B, "logistics", 64,
                       status="escalated", priority=50)
    memory.finish_run(run_id, shipments_checked=2)
    engine.analyze_run(run_id)

    queue = memory.get_open_escalations(run_id=run_id)
    assert [item["finding_id"] for item in queue] == [escalated]


def test_the_boost_moves_a_finding_up_the_queue(memory, engine, db_path):
    run_id = memory.start_run()
    # Uncorrelated but slightly higher priority.
    lonely = record(memory, run_id, WILHELMSHAVEN, "tariff", 70, priority=65)
    # Correlated pair, each starting lower.
    clustered = record(memory, run_id, HAMBURG_A, "logistics", 72, priority=60)
    record(memory, run_id, HAMBURG_B, "logistics", 64, priority=60)
    memory.finish_run(run_id, shipments_checked=3)

    before = [i["finding_id"] for i in memory.get_open_escalations(run_id=run_id)]
    assert before[0] == lonely

    engine.analyze_run(run_id)

    after = memory.get_open_escalations(run_id=run_id)
    assert after[0]["finding_id"] == clustered
    assert after[0]["effective_priority"] == 60 + CORRELATION_PRIORITY_BOOST
    assert after[0]["priority"] == 60          # policy value untouched
    assert after[0]["correlation_boost"] == CORRELATION_PRIORITY_BOOST


# -- the trace step ---------------------------------------------------------


def test_correlation_step_lands_in_the_reasoning_chain(memory, engine):
    run_id = memory.start_run()
    finding_id = record(memory, run_id, HAMBURG_A, "logistics", 72, priority=60)
    record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)
    engine.analyze_run(run_id)

    step = next(s for s in memory.get_finding_reasoning(finding_id)
                if s["stage"] == CORRELATION)

    assert step["origin"] == "system"
    assert step["tool_used"] == "CorrelationEngine.analyze_run"
    assert "2-shipment cluster" in step["content"]
    assert "Port of Hamburg" in step["content"]
    assert HAMBURG_B in step["content"]
    assert f"60 -> {60 + CORRELATION_PRIORITY_BOOST}" in step["content"]
    assert "action is unchanged" in step["content"]


# -- read paths -------------------------------------------------------------


def test_get_correlation_groups_defaults_to_the_latest_run(memory, engine):
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 72)
    record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)
    engine.analyze_run(run_id)

    groups = memory.get_correlation_groups()
    assert len(groups) == 1
    assert groups[0]["monitor_run_id"] == run_id
    assert groups[0]["headline"]
    assert len(groups[0]["members"]) == 2


def test_get_correlation_for_shipment_names_the_others(memory, engine):
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 72)
    record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)
    engine.analyze_run(run_id)

    groups = memory.get_correlation_for_shipment(HAMBURG_A)
    assert len(groups) == 1
    assert groups[0]["cause_label"] == "Port of Hamburg"
    assert groups[0]["other_shipments"] == [HAMBURG_B]

    assert memory.get_correlation_for_shipment(WILHELMSHAVEN) == []


def test_portfolio_view_pulls_it_together(memory, engine):
    run_id = memory.start_run()
    record(memory, run_id, HAMBURG_A, "logistics", 72)
    record(memory, run_id, HAMBURG_B, "logistics", 64)
    record(memory, run_id, WILHELMSHAVEN, "tariff", 55)
    memory.finish_run(run_id, shipments_checked=3, items_promoted=3)
    engine.analyze_run(run_id)

    view = memory.get_portfolio_view()

    assert view["run"]["id"] == run_id
    assert view["counts"]["correlation_groups"] == 1
    assert view["counts"]["correlated_shipments"] == 2
    assert view["counts"]["findings"] == 3
    assert view["counts"]["escalations"] == 3
    assert view["correlated_shipments"] == [HAMBURG_A, HAMBURG_B]
    assert view["correlation_groups"][0]["headline"]


def test_portfolio_view_with_no_runs_is_empty_not_broken(memory):
    view = memory.get_portfolio_view()
    assert view["run"] is None
    assert view["correlation_groups"] == []
    assert view["counts"]["correlation_groups"] == 0


def test_escalation_panel_carries_the_correlation_context(memory, engine):
    run_id = memory.start_run()
    finding_id = record(memory, run_id, HAMBURG_A, "logistics", 72, priority=60)
    record(memory, run_id, HAMBURG_B, "logistics", 64)
    memory.finish_run(run_id, shipments_checked=2)
    engine.analyze_run(run_id)

    panel = memory.get_escalation_with_reasoning(finding_id)
    assert panel["correlation"]["boost"] == CORRELATION_PRIORITY_BOOST
    assert panel["correlation"]["effective_priority"] == 70
    assert panel["correlation"]["groups"][0]["other_shipments"] == [HAMBURG_B]


# -- the seed ---------------------------------------------------------------


def test_the_seeded_latest_run_produces_the_hamburg_cluster(db_path):
    """The demo story must actually correlate in the most recent pass."""
    from seed_demo import seed_demo_history

    seed_demo_history(db_path=db_path)
    memory = MemoryService(db_path)

    latest = memory.runs.latest()
    groups = memory.analyze_correlations(latest["id"])

    port_groups = [g for g in groups if g["cause_type"] == CAUSE_SHARED_PORT]
    assert len(port_groups) == 1

    group = port_groups[0]
    assert group["cause_label"] == "Port of Hamburg"
    assert sorted(group["shipment_ids"]) == ["123456", "123457"]
    assert "routing through Hamburg" in group["headline"]
