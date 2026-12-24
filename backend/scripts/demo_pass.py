"""Focused demo-pass runner. Exercises the REAL ChatbotManager path, scoped to
one shipment and one or two risk lenses instead of the whole fleet - the
same pipeline scripts/live_pass.py runs (agents, memory, escalation policy,
reasoning traces, correlation), just fewer model calls, for live demos on a
tight API budget.

Usage:
    python scripts/demo_pass.py
        Defaults to the highest-variance shipment, through logistics + political
        risk (roughly 4 orchestration turns: scheduler, 2 risk agents, reporting).

    python scripts/demo_pass.py 123456
        Same two domains, on a specific shipment.

    python scripts/demo_pass.py 123456 logistics
        One shipment, one domain (roughly 3 orchestration turns - the cheapest
        real pass available).

    python scripts/demo_pass.py 123456 logistics,political,tariff
        One shipment, all three domains.

Domain names are political, tariff, logistics (case-insensitive, with or
without the _RISK_AGENT suffix).
"""
import asyncio
import os
import sys
import sqlite3
import traceback

from dotenv import load_dotenv
load_dotenv()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.agent_definitions import (
    POLITICAL_RISK_AGENT, TARIFF_RISK_AGENT, LOGISTICS_RISK_AGENT,
)

DB = os.getenv("DB_PATH", "keel.db")

_DOMAIN_ALIASES = {
    "political": POLITICAL_RISK_AGENT,
    "tariff": TARIFF_RISK_AGENT,
    "logistics": LOGISTICS_RISK_AGENT,
    POLITICAL_RISK_AGENT: POLITICAL_RISK_AGENT,
    TARIFF_RISK_AGENT: TARIFF_RISK_AGENT,
    LOGISTICS_RISK_AGENT: LOGISTICS_RISK_AGENT,
}


def parse_domains(raw):
    """Turns 'logistics,political' into agent names, or raises with the valid list."""
    names = []
    for token in raw.split(","):
        token = token.strip()
        key = token.upper() if token.upper() in _DOMAIN_ALIASES else token.lower()
        agent = _DOMAIN_ALIASES.get(key)
        if not agent:
            raise SystemExit(
                f"Unknown risk domain '{token}'. Use one of: political, tariff, logistics"
            )
        names.append(agent)
    return names


def snapshot():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    d = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
         for t in ["monitor_run", "finding_history", "reasoning_trace", "correlation_group"]}
    latest = c.execute(
        "SELECT id,status,started_at,finished_at,shipments_checked,items_promoted,notes "
        "FROM monitor_run ORDER BY id DESC LIMIT 1"
    ).fetchone()
    c.close()
    return d, latest


async def main():
    from managers.chatbot_manager import ChatbotManager
    from config.settings import get_database_connection_string, get_model_deployment_name

    shipment_id = sys.argv[1] if len(sys.argv) > 1 else None
    domains = parse_domains(sys.argv[2]) if len(sys.argv) > 2 else None

    print("model:", get_model_deployment_name())
    print("key prefix:", (os.getenv("ANTHROPIC_API_KEY") or "NONE")[:18])
    print("requested shipment:", shipment_id or "(highest-variance, auto-selected)")
    print("requested domains:", domains or "(default: logistics + political)")

    before, before_run = snapshot()
    print("DB before:", before, "| latest run:", dict(before_run) if before_run else None)

    cm = ChatbotManager(get_database_connection_string())
    print("ChatbotManager constructed OK")

    try:
        resp = await cm.run_focused_pass(shipment_id=shipment_id, domains=domains)
        print("=== run_focused_pass returned ===")
        print("status:", resp.get("status"))
        print("shipment_id:", resp.get("shipment_id"))
        print("domains:", resp.get("domains"))
        print("response head:", (resp.get("response") or resp.get("error") or "")[:500])
    except Exception:
        print("=== run_focused_pass RAISED ===")
        traceback.print_exc()
    finally:
        after, after_run = snapshot()
        print("DB after:", after, "| latest run:", dict(after_run) if after_run else None)

        if after_run and before_run and after_run["id"] != before_run["id"]:
            print(f"\nNew findings this pass: {after['finding_history'] - before['finding_history']}")
            print(f"New run status: {after_run['status']} | notes: {after_run['notes']}")


asyncio.run(main())
