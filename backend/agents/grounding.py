"""Checks that the figures in an answer came from the data behind it.

Language models occasionally state a number nobody gave them. Every figure and
date in an assistant answer is looked up in the tool results of that same
conversation turn; anything that cannot be found is reported to the reader.
Matching respects rounding, so "USD 2.2 million" is supported by 2205066.25.
"""

import json
import re
from datetime import date
from typing import Any, Dict, Iterable, List, Set, Tuple

MONTHS = {name: i for i, name in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"

ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH}(?:,?\s+(\d{{4}}))?", re.I)
MONTH_DAY = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", re.I)
IDENTIFIER = re.compile(r"\b[A-Za-z]+-\d+\b|\bP\d{2}\b")
LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", re.M)
NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"\s?(%|percent\b|k\b|m\b|mn\b|million\b|thousand\b|bn\b|billion\b)?", re.I)

SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6,
         "bn": 1e9, "billion": 1e9}
# Counts this small are ordinary prose ("two of the three shipments").
TRIVIAL = 10

DateKey = Tuple[int, int]


def _take_dates(text: str) -> Tuple[str, List[Tuple[str, DateKey]]]:
    """Pulls dates out as (as written, (month, day)) and blanks them."""
    found: List[Tuple[str, DateKey]] = []

    def taker(month_group: int, day_group: int):
        def take(match: "re.Match[str]") -> str:
            month = match.group(month_group)
            number = int(month) if month.isdigit() else MONTHS[month[:3].lower()]
            found.append((match.group(0).strip(), (number, int(match.group(day_group)))))
            return " "
        return take

    text = ISO_DATE.sub(taker(2, 3), text)
    text = DAY_MONTH.sub(taker(2, 1), text)
    text = MONTH_DAY.sub(taker(1, 2), text)
    return text, found


def _numbers(text: str) -> Iterable[Tuple[str, float, float]]:
    """Yields (as written, value, tolerance from its rounding)."""
    for match in NUMBER.finditer(text):
        digits, unit = match.group(1), (match.group(2) or "").lower()
        value = float(digits.replace(",", ""))
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        step = 10.0 ** -decimals
        if not decimals and "," in digits:
            # "1,200,000" is usually rounded; its trailing zeros say how far.
            step = 10.0 ** (len(digits.replace(",", ""))
                            - len(digits.replace(",", "").rstrip("0")))
        scale = SCALE.get(unit, 1.0)
        if unit in ("%", "percent"):
            scale = 0.01
        yield match.group(0).strip(), value * scale, step * scale / 2


def _source_values(sources: Iterable[Any]) -> Tuple[List[float], Set[DateKey]]:
    values: List[float] = []
    dates: Set[DateKey] = set()

    def walk(item: Any) -> None:
        if isinstance(item, bool) or item is None:
            return
        if isinstance(item, (int, float)):
            values.append(abs(float(item)))
        elif isinstance(item, str):
            text, found = _take_dates(item)
            dates.update(key for _, key in found)
            values.extend(value for _, value, _ in _numbers(text))
        elif isinstance(item, dict):
            for key, value in item.items():
                walk(key)
                walk(value)
        elif isinstance(item, (list, tuple)):
            values.append(float(len(item)))
            for value in item:
                walk(value)

    for source in sources:
        walk(source)
    return values, dates


def check(answer: str, sources: Iterable[Any]) -> Dict[str, Any]:
    """Returns how many figures were checked and which had no support."""
    values, dates = _source_values(sources)
    text, answer_dates = _take_dates(LIST_MARKER.sub(" ", answer))
    text = IDENTIFIER.sub(" ", text)

    checked, unsupported = 0, []
    for written, key in answer_dates:
        checked += 1
        if key not in dates:
            unsupported.append(written)
    for written, value, tolerance in _numbers(text):
        if value == int(value) and value <= TRIVIAL and "%" not in written:
            continue
        if 1900 <= value <= 2100 and value == int(value):
            continue
        checked += 1
        slack = tolerance * 1.001 + 1e-9
        if not any(abs(value - v) <= slack or abs(value - v / 100) <= slack for v in values):
            unsupported.append(written)
    return {
        "checked": checked,
        "supported": checked - len(unsupported),
        "unsupported": list(dict.fromkeys(unsupported)),
    }


def compact(value: Any) -> str:
    """JSON for a model prompt: dates as ISO, no needless whitespace."""
    return json.dumps(value, separators=(",", ":"),
                      default=lambda v: v.isoformat() if isinstance(v, date) else str(v))
