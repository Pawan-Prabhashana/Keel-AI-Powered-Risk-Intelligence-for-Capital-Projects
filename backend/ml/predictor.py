"""Loads the trained delay model once and serves predictions from it."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from ml.features import HISTORY_COLUMNS, build_features
from ml.model import DelayModel

ARTIFACTS = Path(__file__).resolve().parent / "artifacts"


@lru_cache(maxsize=1)
def get_model() -> DelayModel:
    return DelayModel.load(ARTIFACTS)


@lru_cache(maxsize=1)
def get_metrics() -> Dict[str, Any]:
    return json.loads((ARTIFACTS / "metrics.json").read_text())


def predict(shipments: List[Dict[str, Any]], history: List[Dict[str, Any]],
            as_of: str) -> List[Dict[str, Any]]:
    """Scores shipments as rows shaped like PortfolioRepo.shipments().

    `history` rows newer than `as_of` are ignored by the feature builder.
    """
    if not shipments:
        return []
    frame = pd.DataFrame({
        "supplier": [s["supplier_code"] for s in shipments],
        "destination": [s["project_country"] for s in shipments],
        "mode": [s["mode"] for s in shipments],
        "via_hub": 0,
        "ordered": pd.to_datetime([s["ordered_on"] for s in shipments]),
        "scheduled": pd.to_datetime([s["needed_on"] for s in shipments]),
        "value_usd": [s["value_usd"] for s in shipments],
        "weight_kg": [s["weight_kg"] for s in shipments],
        "lines": [s["order_lines"] for s in shipments],
        "as_of": pd.Timestamp(as_of),
    })
    past = pd.DataFrame(history, columns=HISTORY_COLUMNS)
    model = get_model()
    X = build_features(frame, past)
    p_late, mu = model.predict_late(X), model.predict_log_days(X)
    upper = model.quantile_days(p_late, mu, 0.9, conformal=True)
    explanations, outside = model.explain(X), model.out_of_range(X)
    return [
        {
            "p_late": float(p_late[i]),
            "slip_mu": float(mu[i]),
            "slip_sigma": model.sigma,
            "upper90_days": round(float(upper[i]), 1),
            "contributions": explanations[i],
            "out_of_range": outside[i],
        }
        for i in range(len(shipments))
    ]
