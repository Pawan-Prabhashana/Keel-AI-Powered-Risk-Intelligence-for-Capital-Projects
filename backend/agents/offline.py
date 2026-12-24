"""Answers common questions without a language model.

Used when no model key is configured, and by the public demo. It recognises a handful of intents,
calls the same tools and fills in short templates, so the console stays useful
and the demo costs nothing to host.
"""

import re
from datetime import date
from typing import Any, Dict, List, Tuple

from agents.tools import Toolbox

SHIPMENT = re.compile(r"\bKL-?\s?(\d{3,5})\b", re.I)
MONEY = re.compile(
    r"(?:usd|\$|budget(?: of)?|with|spend|have)\s*\$?\s*(\d[\d,.]*)\s*(k|m|million|thousand)?\b",
    re.I)

VERBS = {"approved": "confirmed", "overridden": "overruled", "dismissed": "dismissed"}

HELP = (
    "I am running without a language model, so I can only answer a few kinds of question. Try:\n\n"
    "- Which shipments are most at risk?\n"
    "- Why is KL-1001 late?\n"
    "- What can we do about KL-1002?\n"
    "- How should we spend a budget of $300k?\n"
    "- What is waiting for review?\n"
    "- Which supplier is the least reliable?\n"
    "- Has a port strike happened before?"
)


def _day(iso: str) -> str:
    moment = date.fromisoformat(iso)
    return f"{moment.day} {moment:%B %Y}"


def _usd(amount: float) -> str:
    return f"USD {amount:,.0f}"


def _budget(text: str) -> float:
    match = MONEY.search(text)
    if not match:
        return 0.0
    value = float(match.group(1).replace(",", "").rstrip("."))
    return value * {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}.get(
        (match.group(2) or "").lower(), 1)


def answer(question: str, toolbox: Toolbox) -> Tuple[str, List[Dict[str, Any]]]:
    """Returns the answer and the tool calls it rests on."""
    calls: List[Dict[str, Any]] = []

    def use(name: str, **arguments: Any) -> Dict[str, Any]:
        output = toolbox.call(name, arguments)
        calls.append({"name": name, "input": arguments, "output": output})
        return output

    text = question.lower()
    shipment = SHIPMENT.search(question)

    if shipment:
        shipment_id = f"KL-{shipment.group(1)}"
        if re.search(r"mitigat|option|what can|what should|action|fix|reduce|expedit|rerout", text):
            return _mitigation_answer(use("compare_mitigations", shipment_id=shipment_id)), calls
        return _shipment_answer(use("get_shipment", shipment_id=shipment_id)), calls
    if re.search(r"budget|spend|\$|\busd\b|invest", text) and _budget(question):
        return _plan_answer(use("plan_budget", budget_usd=_budget(question))), calls
    if re.search(r"precedent|before|similar|in the past|previous|ever happened", text):
        return _search_answer(use("search_findings", query=question)), calls
    if re.search(r"escalat|review|queue|decision|waiting|approve", text):
        return _queue_answer(use("get_escalations", limit=5)), calls
    if re.search(r"supplier|vendor|reliab", text):
        return _supplier_answer(use("get_suppliers")), calls
    if re.search(r"risk|late|delay|worst|priorit|portfolio|summary|overview|status|attention|cost",
                 text):
        return _portfolio_answer(use("get_portfolio")), calls
    return HELP, calls


def _shipment_answer(d: Dict[str, Any]) -> str:
    if "error" in d:
        return f"{d['error']} Active shipments: {', '.join(d.get('active_shipments', []))}."
    drivers = "\n".join(f"- {name}: {days:.1f} days"
                        for name, days in list(d["delay_drivers_days"].items())[:4])
    findings = [f for f in d["open_findings"] if f["risk_domain"] != "schedule"]
    noted = "".join(
        f"\n\nOpen {f['risk_domain']} finding (severity {f['severity']}): {f['verdict_text']}"
        for f in findings[:2])
    return (
        f"**{d['id']}, {d['equipment']}** has a {d['chance_of_missing_need_date']:.0%} simulated "
        f"chance of missing its need date of {_day(d['needed_on'])}. The supplier forecasts "
        f"{_day(d['supplier_forecast'])}; 80% of simulated outcomes arrive by "
        f"{_day(d['p80_delivery'])}. Expected delay cost is {_usd(d['expected_delay_cost_usd'])}."
        f"\n\nWhat drives the delay:\n{drivers or '- Nothing significant.'}{noted}"
    )


def _mitigation_answer(d: Dict[str, Any]) -> str:
    if "error" in d:
        return f"{d['error']} Active shipments: {', '.join(d.get('active_shipments', []))}."
    good = [o for o in d["options"] if o["net_benefit"] > 0]
    if not good:
        return (f"No action pays for itself on {d['shipment_id']}. Its expected delay cost is "
                f"{_usd(d['baseline']['expected_cost'])}.")
    lines = "\n".join(
        f"- **{o['label']}** costs {_usd(o['cost'])} and saves {_usd(o['saving'])}"
        + (f", cutting the chance of missing the date to {o['p_miss']:.0%}."
           if o["p_miss"] < d["baseline"]["p_miss"] - 0.005
           else ". It limits the damage; it does not improve the date.")
        for o in good[:4])
    return (f"Best first, for {d['shipment_id']} (now {d['baseline']['p_miss']:.0%} likely to miss "
            f"its date):\n\n{lines}")


def _plan_answer(d: Dict[str, Any]) -> str:
    if not d["actions"]:
        return f"Nothing worth doing fits in {_usd(d['budget'])}."
    lines = "\n".join(f"- {a['shipment_id']}: {a['label'].lower()}, {_usd(a['cost'])}, saves "
                      f"{_usd(a['saving'])}" for a in d["actions"])
    return (f"Spend {_usd(d['cost'])} of {_usd(d['budget'])} for an expected saving of "
            f"{_usd(d['expected_saving'])}:\n\n{lines}")


def _queue_answer(d: Dict[str, Any]) -> str:
    if not d["escalations"]:
        return "Nothing is waiting for a decision."
    lines = "\n".join(f"- {e['shipment_id']} {e['risk_domain']} (severity {e['severity']}): "
                      f"{e['verdict_text']}" for e in d["escalations"])
    return f"The most urgent findings waiting for a decision:\n\n{lines}"


def _supplier_answer(d: Dict[str, Any]) -> str:
    lines = "\n".join(
        f"- {s['name']}: {s['late_rate']:.0%} late over {s['deliveries']} deliveries, "
        f"{s['mean_days_late']:.1f} days late on average"
        for s in d["suppliers"][:5])
    return f"Least reliable first, over the {d['window']}:\n\n{lines}"


def _search_answer(d: Dict[str, Any]) -> str:
    if not d["matches"]:
        return "I found nothing similar in past findings."
    lines = "\n".join(
        f"- {m['shipment_id']}, {_day(m['created_at'][:10])}: {m['verdict_text']}"
        + (f" A reviewer {VERBS[m['human_decision']]} it: \"{m['human_note']}\""
           if m["human_decision"] else "")
        for m in d["matches"][:4])
    return f"Closest past findings:\n\n{lines}"


def _portfolio_answer(d: Dict[str, Any]) -> str:
    if not d["shipments"]:
        return "There are no active shipments."
    risk = d["portfolio_risk_usd"]
    lines = "\n".join(
        f"- **{s['id']}**, {s['equipment']}: {s['chance_of_missing_need_date']:.0%} chance of "
        f"missing {_day(s['needed_on'])}, expected cost {_usd(s['expected_delay_cost_usd'])}"
        for s in d["shipments"][:5])
    return (f"Expected delay cost across the portfolio is {_usd(risk['expected_cost'])}, with a "
            f"1 in 20 chance of exceeding {_usd(risk['p95_cost'])}. The five that matter most:"
            f"\n\n{lines}")
