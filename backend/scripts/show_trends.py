"""Print the full trend picture for every shipment with history.

    python scripts/show_trends.py              # all shipments with findings
    python scripts/show_trends.py 123456       # just one
"""

import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from repositories import FindingsRepo  # noqa: E402
from services.memory_service import MemoryService  # noqa: E402
from services.trend_analyzer import TrendAnalyzer  # noqa: E402

DEFAULT_DB = os.getenv("DB_PATH", os.path.join(BACKEND_DIR, "keel.db"))


def show(shipment_id, memory, analyzer):
    """Prints one shipment's trends and the summary the agent will read."""
    trends = analyzer.analyze(shipment_id)

    print("=" * 78)
    print(f"SHIPMENT {shipment_id}")
    print("=" * 78)

    if not trends["finding_count"]:
        print("  No history on record.\n")
        return

    print(f"  runs        : {trends['run_count']} check(s), "
          f"{trends['finding_count']} finding(s)")
    print(f"  first seen  : {trends['first_seen']}")
    print(f"  last seen   : {trends['last_seen']}")

    print("\n  SEVERITY TRAJECTORY")
    for name, domain in sorted(trends["domains"].items()):
        path = " -> ".join(str(s) for s in domain["severities"])
        print(f"    {name:<10} {domain['recurrence']:<9} {domain['direction']:<7} "
              f"[{path}]  peak={domain['peak_severity']} "
              f"prior_mean={domain['prior_mean_severity']}")

    print("\n  SCHEDULE VARIANCE")
    print(f"    baseline={trends['baseline_variance_days']}d  "
          f"latest={trends['latest_variance_days']}d  "
          f"observations={trends['variance_observations']}")
    if trends["slip_events"]:
        for slip in trends["slip_events"]:
            print(f"    run {slip['run_id']}  {slip['date'][:10]}  "
                  f"incremental=+{slip['incremental_slip_days']}d  "
                  f"cumulative={slip['cumulative_slip_days']}d  "
                  f"(variance now {slip['variance_days']}d)")
        print(f"    slip_count={trends['slip_count']}  "
              f"total_slip_days={trends['total_slip_days']}")
    else:
        print("    no slip events")

    print("\n  FLAGS")
    for flag, value in trends["flags"].items():
        print(f"    {flag:<18} {value}")
    if trends["accelerating_domains"]:
        print(f"    accelerating in   {', '.join(trends['accelerating_domains'])}")

    if trends["human_reviews"]:
        print("\n  HUMAN REVIEWS")
        for review in trends["human_reviews"]:
            print(f"    finding #{review['finding_id']} {review['risk_domain']}: "
                  f"{review['decision']} "
                  f"(corrected_is_material={review['corrected_is_material']})")

    print("\n  SUMMARY THE AGENT READS")
    print(f"    {memory.summarize_history(shipment_id)}")
    print()


def main():
    db_path = DEFAULT_DB
    memory = MemoryService(db_path)
    analyzer = TrendAnalyzer(db_path)

    requested = [a for a in sys.argv[1:] if not a.startswith("-")]
    shipment_ids = requested or FindingsRepo(db_path).distinct_shipments()

    print(f"Database: {db_path}\n")
    for shipment_id in shipment_ids:
        show(shipment_id, memory, analyzer)


if __name__ == "__main__":
    main()
