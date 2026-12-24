"""Tests for Phase 3 trend intelligence.

The headline case: a shipment whose schedule variance goes 0 -> 14 -> 28 has
slipped 14 days twice, not 14 then 28. The old summary got this wrong because
it scraped numbers out of verdict prose; these tests pin the corrected
behaviour to the stored schedule_variance_days column.

    pytest tests/test_trend_analyzer.py -v
"""

import os
import sqlite3

import pytest

from repositories import FeedbackRepo
from services.memory_service import MemoryService
from services.trend_analyzer import (
    CHRONIC_RUN_COUNT,
    DIRECTION_FALLING,
    DIRECTION_FLAT,
    DIRECTION_RISING,
    FLAT_BAND,
    RECURRENCE_NEW,
    RECURRENCE_RECURRING,
    TrendAnalyzer,
)

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(BACKEND_DIR, "sql", "schema_sqlite.sql")

SHIPMENT = "123456"


@pytest.fixture
def db_path(tmp_path):
    """A temp database with the full schema applied."""
    path = str(tmp_path / "keel_trend_test.db")
    conn = sqlite3.connect(path)
    with open(SCHEMA, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def memory(db_path):
    return MemoryService(db_path)


@pytest.fixture
def trends(db_path):
    return TrendAnalyzer(db_path)


def record_checks(memory, checks, shipment_id=SHIPMENT):
    """Records one finding per check, each in its own monitor run.

    Args:
        checks: (risk_domain, severity, schedule_variance_days) tuples,
            oldest first.

    Returns:
        list: The finding ids created.
    """
    finding_ids = []
    for risk_domain, severity, variance in checks:
        run_id = memory.start_run()
        finding_ids.append(memory.record_finding(
            run_id=run_id,
            shipment_id=shipment_id,
            risk_domain=risk_domain,
            severity=severity,
            confidence=70,
            verdict_text="Verdict text mentioning 28 days, which must be ignored.",
            schedule_variance_days=variance,
        ))
        memory.finish_run(run_id, shipments_checked=1)
    return finding_ids


# -- the correctness fix ----------------------------------------------------


def test_two_equal_slips_report_14_and_14_not_14_and_28(memory, trends):
    """0 -> 14 -> 28 is two 14-day slips; 28 is the cumulative, not a slip."""
    record_checks(memory, [
        ("logistics", 20, 0),
        ("schedule", 66, 14),
        ("schedule", 81, 28),
    ])

    result = trends.analyze(SHIPMENT)
    slips = result["slip_events"]

    assert len(slips) == 2
    assert [s["incremental_slip_days"] for s in slips] == [14, 14]
    assert [s["cumulative_slip_days"] for s in slips] == [14, 28]

    # The specific regression: 28 must never appear as an incremental slip.
    assert 28 not in [s["incremental_slip_days"] for s in slips]

    assert result["total_slip_days"] == 28
    assert result["cumulative_slip_days"] == 28
    assert result["baseline_variance_days"] == 0
    assert result["latest_variance_days"] == 28
    assert result["flags"]["repeated_slip"] is True


def test_summary_text_reports_incremental_slips(memory):
    """The agent-facing summary must say 14d then +14d, never 14d then 28d."""
    record_checks(memory, [
        ("logistics", 20, 0),
        ("schedule", 66, 14),
        ("schedule", 81, 28),
    ])

    summary = memory.summarize_history(SHIPMENT)
    print(summary)

    assert "Slipped twice" in summary
    assert "+14d" in summary
    assert "28d cumulative" in summary
    # The old, wrong rendering.
    assert "+28d" not in summary
    assert "28d cited" not in summary


def test_slip_numbers_ignore_verdict_prose(memory, trends):
    """Verdict text full of day counts must not influence the numbers."""
    run_id = memory.start_run()
    memory.record_finding(run_id, SHIPMENT, "schedule", 50, 70,
                          "Slipped 99 days, then another 45 days.",
                          schedule_variance_days=0)
    memory.finish_run(run_id, shipments_checked=1)

    run_id = memory.start_run()
    memory.record_finding(run_id, SHIPMENT, "schedule", 60, 70,
                          "Slipped 99 days, then another 45 days.",
                          schedule_variance_days=7)
    memory.finish_run(run_id, shipments_checked=1)

    result = trends.analyze(SHIPMENT)
    assert [s["incremental_slip_days"] for s in result["slip_events"]] == [7]
    assert result["total_slip_days"] == 7


def test_recovered_variance_is_not_a_slip(memory, trends):
    """Variance moving back toward plan produces no slip event."""
    record_checks(memory, [
        ("schedule", 60, 14),
        ("schedule", 30, 7),
        ("schedule", 20, 0),
    ])

    result = trends.analyze(SHIPMENT)
    assert result["slip_events"] == []
    assert result["flags"]["repeated_slip"] is False
    assert result["latest_variance_days"] == 0


def test_first_observation_is_a_baseline_not_a_slip(memory, trends):
    """A single variance reading cannot be a slip - nothing moved yet."""
    record_checks(memory, [("schedule", 66, 14)])

    result = trends.analyze(SHIPMENT)
    assert result["slip_events"] == []
    assert result["baseline_variance_days"] == 14
    assert result["variance_observations"] == 1


def test_findings_without_variance_are_skipped(memory, trends):
    """Null variance rows do not break or distort the series."""
    record_checks(memory, [
        ("schedule", 40, 0),
        ("political", 30, None),
        ("schedule", 70, 21),
    ])

    result = trends.analyze(SHIPMENT)
    assert result["variance_observations"] == 2
    assert [s["incremental_slip_days"] for s in result["slip_events"]] == [21]


# -- severity direction -----------------------------------------------------


def test_direction_rising(memory, trends):
    record_checks(memory, [("logistics", 55, 0), ("logistics", 66, 0), ("logistics", 81, 0)])

    domain = trends.analyze(SHIPMENT)["domains"]["logistics"]
    assert domain["severities"] == [55, 66, 81]
    assert domain["direction"] == DIRECTION_RISING
    assert domain["prior_mean_severity"] == 60.5
    assert domain["peak_severity"] == 81
    assert domain["latest_severity"] == 81


def test_direction_falling(memory, trends):
    record_checks(memory, [("logistics", 68, 0), ("logistics", 60, 0), ("logistics", 25, 0)])

    domain = trends.analyze(SHIPMENT)["domains"]["logistics"]
    assert domain["direction"] == DIRECTION_FALLING


def test_direction_flat_inside_the_band(memory, trends):
    """A wobble no bigger than FLAT_BAND is not a trend."""
    record_checks(memory, [("logistics", 40, 0), ("logistics", 44, 0),
                           ("logistics", 42 + FLAT_BAND, 0)])

    domain = trends.analyze(SHIPMENT)["domains"]["logistics"]
    assert domain["direction"] == DIRECTION_FLAT


def test_single_check_has_no_direction(memory, trends):
    record_checks(memory, [("logistics", 90, 0)])

    domain = trends.analyze(SHIPMENT)["domains"]["logistics"]
    assert domain["direction"] == DIRECTION_FLAT
    assert domain["prior_mean_severity"] is None


# -- recurrence -------------------------------------------------------------


def test_new_vs_recurring_per_domain(memory, trends):
    record_checks(memory, [
        ("logistics", 40, 0),
        ("logistics", 55, 0),
        ("tariff", 35, 0),
    ])

    domains = trends.analyze(SHIPMENT)["domains"]
    assert domains["logistics"]["recurrence"] == RECURRENCE_RECURRING
    assert domains["logistics"]["checks"] == 2
    assert domains["tariff"]["recurrence"] == RECURRENCE_NEW
    assert domains["tariff"]["checks"] == 1

    assert trends.recurrence_for_domain(SHIPMENT, "logistics") == RECURRENCE_RECURRING
    assert trends.recurrence_for_domain(SHIPMENT, "tariff") == RECURRENCE_NEW
    assert trends.recurrence_for_domain(SHIPMENT, "political") == RECURRENCE_NEW


def test_summary_labels_new_and_recurring(memory):
    record_checks(memory, [("logistics", 40, 0), ("logistics", 60, 0), ("tariff", 35, 0)])

    summary = memory.summarize_history(SHIPMENT)
    assert "RECURRING logistics" in summary
    assert "NEW tariff" in summary


# -- flags ------------------------------------------------------------------


def test_accelerating_requires_rising_and_a_new_peak(memory, trends):
    """Rising off a dip is not acceleration - the peak must be the latest value."""
    record_checks(memory, [
        ("logistics", 20, 0),
        ("logistics", 80, 0),
        ("logistics", 55, 0),
        ("logistics", 70, 0),
    ])

    result = trends.analyze(SHIPMENT)
    domain = result["domains"]["logistics"]
    assert domain["direction"] == DIRECTION_RISING       # 70 vs mean 51.7
    assert domain["peak_severity"] == 80                 # ... but 80 was higher
    assert result["flags"]["risk_accelerating"] is False
    assert result["accelerating_domains"] == []


def test_accelerating_when_latest_is_the_peak(memory, trends):
    record_checks(memory, [("schedule", 40, 0), ("schedule", 66, 0), ("schedule", 81, 0)])

    result = trends.analyze(SHIPMENT)
    assert result["flags"]["risk_accelerating"] is True
    assert result["accelerating_domains"] == ["schedule"]


def test_chronic_flag_counts_runs(memory, trends):
    record_checks(memory, [("logistics", 30, 0)] * (CHRONIC_RUN_COUNT - 1))
    assert trends.analyze(SHIPMENT)["flags"]["chronic"] is False

    record_checks(memory, [("logistics", 30, 0)])
    result = trends.analyze(SHIPMENT)
    assert result["run_count"] == CHRONIC_RUN_COUNT
    assert result["flags"]["chronic"] is True


# -- thin and absent data ---------------------------------------------------


def test_no_history_degrades_quietly(trends):
    result = trends.analyze("999999")

    assert result["run_count"] == 0
    assert result["finding_count"] == 0
    assert result["domains"] == {}
    assert result["slip_events"] == []
    assert result["first_seen"] is None
    assert result["flags"] == {
        "repeated_slip": False, "risk_accelerating": False, "chronic": False
    }


def test_single_run_is_new_with_no_trend(memory, trends):
    record_checks(memory, [("political", 45, None)])

    result = trends.analyze(SHIPMENT)
    assert result["run_count"] == 1
    assert result["domains"]["political"]["recurrence"] == RECURRENCE_NEW
    assert result["domains"]["political"]["direction"] == DIRECTION_FLAT
    assert result["slip_events"] == []
    assert result["flags"]["chronic"] is False

    summary = memory.summarize_history(SHIPMENT)
    assert "NEW political" in summary
    assert "No schedule variance history yet." in summary


def test_summary_with_no_history_at_all(memory):
    assert "no prior findings" in memory.summarize_history("999999")


# -- human feedback surfaces in the summary ---------------------------------


def test_summary_warns_about_a_human_override(memory, db_path):
    finding_ids = record_checks(memory, [("political", 40, 0), ("political", 45, 0)])
    FeedbackRepo(db_path).create(
        finding_id=finding_ids[0],
        decision="overridden",
        reviewer_note="Not material.",
        corrected_is_material=0,
    )

    summary = memory.summarize_history(SHIPMENT)
    assert "overrode a prior political finding as NOT material" in summary
    assert "do not re-escalate" in summary


def test_trends_expose_human_reviews(memory, db_path, trends):
    finding_ids = record_checks(memory, [("logistics", 70, 0)])
    FeedbackRepo(db_path).create(
        finding_id=finding_ids[0], decision="approved", reviewer_note="Correct."
    )

    reviews = trends.analyze(SHIPMENT)["human_reviews"]
    assert len(reviews) == 1
    assert reviews[0]["decision"] == "approved"
    assert reviews[0]["risk_domain"] == "logistics"


# -- the seeded demo story --------------------------------------------------


def test_seeded_demo_shipment_shows_two_14_day_slips(db_path):
    """The 6-week seed must reproduce the intended 14/14 story."""
    from seed_demo import SHIP_1, seed_demo_history

    seed_demo_history(db_path=db_path)
    result = TrendAnalyzer(db_path).analyze(SHIP_1)

    assert [s["incremental_slip_days"] for s in result["slip_events"]] == [14, 14]
    assert result["cumulative_slip_days"] == 28
    assert result["flags"]["repeated_slip"] is True
    assert result["flags"]["chronic"] is True
    assert result["domains"]["schedule"]["severities"] == [66, 81]
    assert result["domains"]["schedule"]["recurrence"] == RECURRENCE_RECURRING
