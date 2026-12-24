"""Train and evaluate the delivery delay model.

    python -m ml.train                # evaluate, then fit and save the final model
    python -m ml.train --check        # evaluate and compare with the saved metrics

Evaluation replays history. At the start of every quarter the model is refitted
on deliveries completed at least 30 days earlier, then scored on that quarter.
Design choices (features, blend, tree size) were made on 2011 to 2013; the
numbers reported here come from 2014 and 2015, which were held back.
"""

import argparse
import json
from pathlib import Path
from typing import Any, Callable, Dict, Tuple

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score

from ml.features import FEATURES, FORECAST_HORIZON_DAYS, LABELS, build_features, with_horizon
from ml.model import DelayModel

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent / "data" / "scms_shipments.csv.gz"
ARTIFACTS = ROOT / "artifacts"

WARMUP_START = "2013Q1"     # only used to calibrate the conformal margin
TEST_START, TEST_END = "2014Q1", "2015Q3"
COVERAGE_TARGET = 0.90
BOOTSTRAP_ROUNDS = 1000


def load() -> Tuple[pd.DataFrame, pd.DataFrame]:
    shipments = with_horizon(pd.read_csv(DATA, parse_dates=["ordered", "scheduled", "delivered"]))
    shipments["delay_days"] = (shipments["delivered"] - shipments["scheduled"]).dt.days
    return shipments, build_features(shipments, shipments)


def replay(shipments: pd.DataFrame, X: pd.DataFrame) -> pd.DataFrame:
    """Quarterly refit and forecast. Returns one row per forecast shipment."""
    quarter = shipments["scheduled"].dt.to_period("Q")
    delay = shipments["delay_days"].to_numpy()
    parts = []
    for q in pd.period_range(WARMUP_START, TEST_END, freq="Q"):
        cutoff = q.start_time - pd.Timedelta(days=FORECAST_HORIZON_DAYS)
        train = ((shipments["delivered"] < cutoff) & (shipments["scheduled"] < cutoff)).to_numpy()
        test = (quarter == q).to_numpy()
        if not test.any():
            continue
        model = DelayModel.fit(X[train], delay[train], shipments.loc[train, "scheduled"])
        p, mu = model.predict_late(X[test]), model.predict_log_days(X[test])
        parts.append(pd.DataFrame({
            "quarter": q,
            "scheduled": shipments.loc[test, "scheduled"],
            "delivered": shipments.loc[test, "delivered"],
            "delay": delay[test],
            "p_late": p,
            "lane_rate": X.loc[test, "lane_late_rate"],
            "network_rate": X.loc[test, "network_late_rate"],
            "constant": float((delay[train] > 0).mean()),
            "expected_days": model.expected_days(p, mu),
            "upper90": model.quantile_days(p, mu, COVERAGE_TARGET),
        }))
    return pd.concat(parts)


def conformal_margin(forecasts: pd.DataFrame, cutoff: pd.Timestamp) -> float:
    """Margin that makes the 90% bound hold on the 12 months before `cutoff`."""
    recent = forecasts[
        (forecasts["delivered"] < cutoff)
        & (forecasts["scheduled"] >= cutoff - pd.DateOffset(months=12))
    ]
    if len(recent) < 50:
        return 0.0
    score = np.sort((recent["delay"].clip(lower=0) - recent["upper90"]).to_numpy())
    rank = int(np.ceil((len(score) + 1) * COVERAGE_TARGET)) - 1
    return float(score[min(rank, len(score) - 1)])


def probability_metrics(y: np.ndarray, p: np.ndarray) -> Dict[str, float]:
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return {
        "roc_auc": round(float(roc_auc_score(y, p)), 4) if len(np.unique(p)) > 1 else 0.5,
        "average_precision": round(float(average_precision_score(y, p)), 4),
        "brier": round(float(brier_score_loss(y, p)), 4),
        "log_loss": round(float(log_loss(y, p)), 4),
    }


def bootstrap_gain(y: np.ndarray, p: np.ndarray, base: np.ndarray,
                   metric: Callable[[np.ndarray, np.ndarray], float]) -> Dict[str, float]:
    """95% interval for metric(model) - metric(baseline), resampling shipments."""
    rng = np.random.default_rng(7)
    gains = []
    for _ in range(BOOTSTRAP_ROUNDS):
        i = rng.integers(0, len(y), len(y))
        if y[i].min() != y[i].max():
            gains.append(metric(y[i], p[i]) - metric(y[i], base[i]))
    return {
        "mean": round(float(metric(y, p) - metric(y, base)), 4),
        "low": round(float(np.percentile(gains, 2.5)), 4),
        "high": round(float(np.percentile(gains, 97.5)), 4),
    }


def evaluate(forecasts: pd.DataFrame) -> Dict[str, Any]:
    forecasts = forecasts.copy()
    forecasts["margin"] = 0.0
    for q in forecasts["quarter"].unique():
        cutoff = q.start_time - pd.Timedelta(days=FORECAST_HORIZON_DAYS)
        forecasts.loc[forecasts["quarter"] == q, "margin"] = conformal_margin(forecasts, cutoff)

    test = forecasts[forecasts["quarter"] >= pd.Period(TEST_START)]
    y = (test["delay"] > 0).to_numpy().astype(int)
    p = test["p_late"].to_numpy()
    lane = test["lane_rate"].to_numpy()

    edges = np.quantile(p, np.linspace(0, 1, 9))
    which = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, 7)
    reliability = [
        {
            "predicted": round(float(p[which == b].mean()), 4),
            "observed": round(float(y[which == b].mean()), 4),
            "count": int((which == b).sum()),
        }
        for b in range(8) if (which == b).any()
    ]
    ece = sum(r["count"] * abs(r["predicted"] - r["observed"]) for r in reliability) / len(y)

    top = np.argsort(-p)[: len(p) // 5]
    days = test["delay"].clip(lower=0)
    bound = (test["upper90"] + test["margin"]).clip(lower=0)

    return {
        "test_period": f"{TEST_START} to {TEST_END}",
        "test_shipments": int(len(test)),
        "test_late_rate": round(float(y.mean()), 4),
        "model": probability_metrics(y, p),
        "baselines": {
            "lane_record": probability_metrics(y, lane),
            "network_rate": probability_metrics(y, test["network_rate"].to_numpy()),
            "constant": probability_metrics(y, test["constant"].to_numpy()),
        },
        "gain_over_lane_record": {
            "roc_auc": bootstrap_gain(y, p, lane, roc_auc_score),
            "average_precision": bootstrap_gain(y, p, lane, average_precision_score),
            "brier": bootstrap_gain(y, p, lane, brier_score_loss),
        },
        "calibration_error": round(float(ece), 4),
        "reliability": reliability,
        "top_fifth": {
            "share_of_late_caught": round(float(y[top].sum() / y.sum()), 4),
            "precision": round(float(y[top].mean()), 4),
        },
        "delay_bound": {
            "target_coverage": COVERAGE_TARGET,
            "raw_coverage": round(float((days <= test["upper90"]).mean()), 4),
            "conformal_coverage": round(float((days <= bound).mean()), 4),
            "mean_bound_days": round(float(bound.mean()), 2),
        },
        "expected_days": {
            "mae": round(float((test["expected_days"] - days).abs().mean()), 2),
            "mean_predicted": round(float(test["expected_days"].mean()), 2),
            "mean_observed": round(float(days.mean()), 2),
        },
    }


def run(save: bool = True) -> Dict[str, Any]:
    shipments, X = load()
    forecasts = replay(shipments, X)
    metrics = evaluate(forecasts)

    model = DelayModel.fit(X, shipments["delay_days"].to_numpy(), shipments["scheduled"])
    model.conformal_margin_days = conformal_margin(forecasts, shipments["scheduled"].max())
    gain = model.classifier.feature_importance("gain")
    metrics["feature_importance"] = sorted(
        (
            {"feature": f, "label": LABELS[f], "share": round(float(g / gain.sum()), 4)}
            for f, g in zip(FEATURES, gain, strict=True)
        ),
        key=lambda item: -item["share"],
    )
    metrics["training"] = {
        "dataset": "USAID SCMS Delivery History (public domain)",
        "shipments": int(len(shipments)),
        "suppliers": int(shipments["supplier"].nunique()),
        "countries": int(shipments["destination"].nunique()),
        "period": f"{shipments['scheduled'].min():%Y-%m} to {shipments['scheduled'].max():%Y-%m}",
        "late_rate": round(float((shipments["delay_days"] > 0).mean()), 4),
        "horizon_days": FORECAST_HORIZON_DAYS,
    }
    model.meta = metrics["training"]
    if save:
        model.save(ARTIFACTS)
        (ARTIFACTS / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="fail if results drift from the saved metrics; write nothing")
    args = parser.parse_args()
    metrics = run(save=not args.check)
    print(json.dumps({k: metrics[k] for k in (
        "test_period", "test_shipments", "model", "baselines", "gain_over_lane_record",
        "calibration_error", "top_fifth", "delay_bound", "expected_days")}, indent=2))
    if args.check:
        saved = json.loads((ARTIFACTS / "metrics.json").read_text())
        for name, value in metrics["model"].items():
            if abs(value - saved["model"][name]) > 0.01:
                raise SystemExit(f"{name} moved from {saved['model'][name]} to {value}")
        print("Matches the saved metrics.")


if __name__ == "__main__":
    main()
