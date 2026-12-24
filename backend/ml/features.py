"""Feature engineering shared by training and serving.

There is exactly one implementation so the model sees the same numbers in
production that it saw in training. Every history feature is computed strictly
from deliveries completed before the forecast's `as_of` date, which is what
keeps future outcomes out of the inputs.
"""

from typing import Dict, List

import numpy as np
import pandas as pd

# Forecasts are made this many days ahead of the scheduled delivery.
FORECAST_HORIZON_DAYS = 30
HISTORY_WINDOW_DAYS = 365
# Pseudo-observations pulling thin histories towards the network average.
SHRINKAGE = 8.0
DELAY_CLIP = (-60, 120)

MODES = ["air", "air_charter", "ocean", "road", "unknown"]

HISTORY_COLUMNS = ["supplier", "destination", "mode", "via_hub", "scheduled", "delivered"]

FEATURES: List[str] = [
    "supplier_late_rate", "supplier_mean_delay", "supplier_volume",
    "destination_late_rate", "destination_mean_delay",
    "lane_late_rate", "lane_mean_delay", "lane_volume",
    "mode_late_rate", "network_late_rate",
    "lead_time_days", "log_value", "log_weight", "lines",
    "via_hub", "mode",
]

# More past lateness must never lower the predicted risk.
MONOTONE = {
    name: 1 for name in FEATURES if name.endswith(("late_rate", "mean_delay"))
}

LABELS: Dict[str, str] = {
    "supplier_late_rate": "Supplier's late rate, last 12 months",
    "supplier_mean_delay": "Supplier's average delay, last 12 months",
    "supplier_volume": "Supplier's delivery count, last 12 months",
    "destination_late_rate": "Late rate into this country",
    "destination_mean_delay": "Average delay into this country",
    "lane_late_rate": "Late rate for this supplier and country pair",
    "lane_mean_delay": "Average delay for this supplier and country pair",
    "lane_volume": "Deliveries on this supplier and country pair",
    "mode_late_rate": "Late rate for this transport mode",
    "network_late_rate": "Late rate across all deliveries, last 12 months",
    "lead_time_days": "Planned lead time",
    "log_value": "Order value",
    "log_weight": "Shipment weight",
    "lines": "Order lines in the shipment",
    "via_hub": "Ships through a regional hub",
    "mode": "Transport mode",
}


def _days(series: pd.Series) -> np.ndarray:
    return pd.to_datetime(series).to_numpy().astype("datetime64[D]")


def build_features(shipments: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """Builds the model matrix for `shipments`.

    Args:
        shipments: supplier, destination, mode, via_hub, ordered, scheduled,
            value_usd, weight_kg, lines and as_of.
        history: past deliveries with HISTORY_COLUMNS. May contain rows newer
            than a shipment's as_of; those are ignored for that shipment.
    """
    history = history.dropna(subset=["scheduled", "delivered"])
    delivered = _days(history["delivered"])
    raw_delay = (delivered - _days(history["scheduled"])).astype("timedelta64[D]").astype(float)
    late = (raw_delay > 0).astype(float)
    delay = np.clip(raw_delay, *DELAY_CLIP)

    order = np.argsort(delivered, kind="stable")
    delivered, late, delay = delivered[order], late[order], delay[order]

    def keys(frame: pd.DataFrame) -> Dict[str, np.ndarray]:
        supplier = frame["supplier"].astype(str).to_numpy()
        destination = frame["destination"].astype(str).to_numpy()
        mode = frame["mode"].astype(str) + "|" + frame["via_hub"].astype(int).astype(str)
        return {
            "supplier": supplier,
            "destination": destination,
            "lane": np.char.add(np.char.add(supplier.astype(str), "|"), destination.astype(str)),
            "mode": mode.to_numpy(),
        }

    past = {name: values[order] for name, values in keys(history).items()} if len(history) else {}
    now = keys(shipments)
    as_of = _days(shipments["as_of"])
    end = np.searchsorted(delivered, as_of, side="left")
    start = np.searchsorted(
        delivered, as_of - np.timedelta64(HISTORY_WINDOW_DAYS, "D"), side="left"
    )

    rows = []
    for i in range(len(shipments)):
        window = slice(start[i], end[i])
        w_late, w_delay = late[window], delay[window]
        network_rate = float((w_late.sum() + 1.0) / (len(w_late) + 10.0))
        network_delay = float(w_delay.sum() / (len(w_delay) + 10.0))
        row = {"network_late_rate": network_rate}
        for name in ("supplier", "destination", "lane", "mode"):
            mask = past[name][window] == now[name][i] if past else np.zeros(0, bool)
            n = float(mask.sum())
            row[f"{name}_late_rate"] = (
                float(w_late[mask].sum()) + SHRINKAGE * network_rate) / (n + SHRINKAGE)
            row[f"{name}_mean_delay"] = (
                float(w_delay[mask].sum()) + SHRINKAGE * network_delay) / (n + SHRINKAGE)
            row[f"{name}_volume"] = np.log1p(n)
        rows.append(row)

    out = pd.DataFrame(rows, index=shipments.index)
    out["lead_time_days"] = (
        pd.to_datetime(shipments["scheduled"]) - pd.to_datetime(shipments["ordered"])
    ).dt.days.astype(float)
    out["log_value"] = np.log1p(shipments["value_usd"].astype(float).clip(lower=0))
    out["log_weight"] = np.log1p(shipments["weight_kg"].astype(float).clip(lower=0))
    out["lines"] = shipments["lines"].astype(float)
    out["via_hub"] = shipments["via_hub"].astype(float)
    out["mode"] = pd.Categorical(shipments["mode"], categories=MODES)
    return out[FEATURES]


def with_horizon(shipments: pd.DataFrame, days: int = FORECAST_HORIZON_DAYS) -> pd.DataFrame:
    """Stamps the as_of date used in training: `days` before the scheduled date."""
    out = shipments.copy()
    out["as_of"] = pd.to_datetime(out["scheduled"]) - pd.Timedelta(days=days)
    return out
