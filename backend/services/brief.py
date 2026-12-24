"""Writes a shipment's risk brief as a Word document."""

import io
from datetime import date
from typing import Any, Dict, List, Sequence

from docx import Document
from docx.shared import Pt, RGBColor


def _day(iso: str) -> str:
    moment = date.fromisoformat(iso[:10])
    return f"{moment.day} {moment:%B %Y}"


def _usd(amount: float) -> str:
    return f"USD {amount:,.0f}"


def _table(document, header: Sequence[str], rows: List[Sequence[str]]) -> None:
    table = document.add_table(rows=1, cols=len(header), style="Light List Accent 1")
    for cell, text in zip(table.rows[0].cells, header, strict=True):
        cell.text = text
    for row in rows:
        for cell, text in zip(table.add_row().cells, row, strict=True):
            cell.text = str(text)


def build_brief(detail: Dict[str, Any], mitigations: Dict[str, Any]) -> bytes:
    shipment, forecast = detail["shipment"], detail["forecast"]
    document = Document()
    document.styles["Normal"].font.name = "Calibri"
    document.styles["Normal"].font.size = Pt(11)
    document.core_properties.title = f"{shipment['id']} risk brief"
    document.core_properties.author = "Keel"

    document.add_heading(f"{shipment['id']}: {shipment['equipment']}", 0)
    meta = document.add_paragraph()
    run = meta.add_run(
        f"{shipment['project_name']}  |  {shipment['supplier_name']}  |  "
        f"{shipment['origin_port']} to {shipment['destination_port']}  |  "
        f"Prepared {_day(forecast['as_of'])}")
    run.font.color.rgb = RGBColor(0x5A, 0x64, 0x72)

    document.add_paragraph(
        f"There is a {forecast['p_miss']:.0%} simulated chance that this shipment misses its need "
        f"date of {_day(forecast['needed_on'])}. The supplier forecasts "
        f"{_day(forecast['forecast_on'])}. Allowing for uncertainty, 80% of outcomes arrive by "
        f"{_day(forecast['p80_on'])}. The expected cost of delay is "
        f"{_usd(forecast['expected_cost'])}.")

    document.add_heading("What drives the delay", 1)
    if forecast["drivers"]:
        _table(document, ("Cause", "Expected days late"),
               [(d["label"], f"{d['days']:.1f}") for d in forecast["drivers"][:6]])
    else:
        document.add_paragraph("No single cause adds measurable delay.")

    document.add_heading("Open findings", 1)
    for finding in detail["findings"]:
        paragraph = document.add_paragraph(style="List Bullet")
        paragraph.add_run(f"{finding['risk_domain'].capitalize()} "
                          f"(severity {finding['severity']}, confidence {finding['confidence']}). "
                          ).bold = True
        paragraph.add_run(finding["verdict_text"] or "")
        decision = finding["human_decision"]
        if decision:
            note = f": {decision['reviewer_note']}" if decision["reviewer_note"] else "."
            paragraph.add_run(f" Reviewer {decision['decision']}{note}").italic = True

    document.add_heading("Options", 1)
    if mitigations["options"]:
        _table(document, ("Action", "Cost", "Expected saving", "Chance of missing the date"),
               [(o["label"], _usd(o["cost"]), _usd(o["saving"]), f"{o['p_miss']:.0%}")
                for o in mitigations["options"]])
    else:
        document.add_paragraph("No mitigation applies at this stage.")

    document.add_paragraph()
    note = document.add_paragraph().add_run(
        "Forecasts come from a schedule simulation and a delay model trained on public delivery "
        "records. Costs and effects of options are planning assumptions, not quotes.")
    note.font.size = Pt(9)
    note.italic = True

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
