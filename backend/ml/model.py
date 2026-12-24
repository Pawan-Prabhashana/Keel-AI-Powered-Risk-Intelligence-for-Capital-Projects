"""The delivery delay model: how likely a shipment is late, and by how long.

Two parts:

  * P(late): a gradient-boosted classifier with monotonic constraints, averaged
    in log-odds with the shrunken 12-month late rate of the shipment's own lane.
    Trees cannot predict above the late rates they were trained on, so the lane
    record carries the model through periods of drift.
  * Days late, given late: a log-normal around a boosted mean.

Together they form a hurdle distribution over days late, which the schedule
simulator samples from directly.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.stats import norm

from ml.features import FEATURES, LABELS, MODES, MONOTONE

CLASSIFIER_PARAMS = {
    "objective": "binary",
    "learning_rate": 0.02,
    "num_leaves": 8,
    "min_child_samples": 40,
    "feature_fraction": 0.5,
    "bagging_fraction": 0.7,
    "bagging_freq": 1,
    "lambda_l2": 20.0,
}
CLASSIFIER_ROUNDS = 300

MAGNITUDE_PARAMS = {
    "objective": "regression",
    "learning_rate": 0.03,
    "num_leaves": 4,
    "min_child_samples": 30,
    "feature_fraction": 0.5,
    "lambda_l2": 20.0,
}
MAGNITUDE_ROUNDS = 120

COMMON = {"verbose": -1, "seed": 7, "deterministic": True, "force_row_wise": True, "num_threads": 2}
RECENCY_HALF_LIFE_YEARS = 2.0
BLEND_WEIGHT = 0.5


def logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), 1e-3, 1 - 1e-3)
    return np.log(p / (1 - p))


def sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.asarray(z, dtype=float)))


def recency_weights(scheduled: pd.Series) -> np.ndarray:
    age_years = (scheduled.max() - scheduled).dt.days.to_numpy() / 365.0
    return 0.5 ** (age_years / RECENCY_HALF_LIFE_YEARS)


@dataclass
class DelayModel:
    classifier: lgb.Booster
    magnitude: lgb.Booster
    sigma: float
    # Added to the 90% upper bound so it holds on recent outcomes.
    conformal_margin_days: float = 0.0
    feature_ranges: Dict[str, List[float]] = field(default_factory=dict)
    meta: Dict[str, Any] = field(default_factory=dict)

    # -- fitting ------------------------------------------------------------

    @classmethod
    def fit(cls, X: pd.DataFrame, delay_days: np.ndarray, scheduled: pd.Series) -> "DelayModel":
        late = delay_days > 0
        weights = recency_weights(scheduled)
        classifier = lgb.train(
            {**COMMON, **CLASSIFIER_PARAMS,
             "monotone_constraints": [MONOTONE.get(name, 0) for name in FEATURES]},
            lgb.Dataset(X, late.astype(int), weight=weights),
            CLASSIFIER_ROUNDS,
        )
        target = np.log1p(delay_days[late].astype(float))
        magnitude = lgb.train(
            {**COMMON, **MAGNITUDE_PARAMS},
            lgb.Dataset(X[late], target, weight=weights[late]),
            MAGNITUDE_ROUNDS,
        )
        sigma = float(np.std(target - magnitude.predict(X[late])))
        numeric = X.drop(columns="mode")
        ranges = {
            name: [float(numeric[name].quantile(0.01)), float(numeric[name].quantile(0.99))]
            for name in numeric
        }
        return cls(classifier, magnitude, sigma, feature_ranges=ranges)

    # -- prediction ---------------------------------------------------------

    def predict_late(self, X: pd.DataFrame) -> np.ndarray:
        tree = self.classifier.predict(X, raw_score=True)
        lane = logit(X["lane_late_rate"].to_numpy())
        return sigmoid(BLEND_WEIGHT * tree + (1 - BLEND_WEIGHT) * lane)

    def predict_log_days(self, X: pd.DataFrame) -> np.ndarray:
        """Mean of log(1 + days late) among late deliveries."""
        return self.magnitude.predict(X)

    def quantile_days(
        self, p_late: np.ndarray, mu: np.ndarray, q: float, conformal: bool = False
    ) -> np.ndarray:
        """Quantile of days late (0 when on time) under the hurdle distribution."""
        p_late, mu = np.asarray(p_late, float), np.asarray(mu, float)
        inner = (q - (1 - p_late)) / np.clip(p_late, 1e-9, None)
        days = np.where(
            inner > 0,
            np.expm1(mu + self.sigma * norm.ppf(np.clip(inner, 1e-6, 1 - 1e-6))),
            0.0,
        )
        days = np.clip(days, 0, None)
        return np.clip(days + self.conformal_margin_days, 0, None) if conformal else days

    def expected_days(self, p_late: np.ndarray, mu: np.ndarray) -> np.ndarray:
        return np.asarray(p_late) * np.clip(np.expm1(np.asarray(mu) + self.sigma**2 / 2), 0, None)

    def explain(self, X: pd.DataFrame, top: int = 6) -> List[List[Dict[str, Any]]]:
        """Exact TreeSHAP attributions, in log-odds, for the blended score."""
        shap = self.classifier.predict(X, pred_contrib=True)
        contributions = BLEND_WEIGHT * shap[:, :-1]
        # The lane term is measured against the network average, so a lane that
        # is merely typical contributes nothing.
        lane = logit(X["lane_late_rate"].to_numpy()) - logit(X["network_late_rate"].to_numpy())
        contributions[:, FEATURES.index("lane_late_rate")] += (1 - BLEND_WEIGHT) * lane

        out = []
        for row in range(len(X)):
            order = np.argsort(-np.abs(contributions[row]))[:top]
            out.append([
                {
                    "feature": FEATURES[j],
                    "label": LABELS[FEATURES[j]],
                    "value": _plain(X.iloc[row][FEATURES[j]]),
                    "contribution": round(float(contributions[row][j]), 4),
                }
                for j in order
            ])
        return out

    def out_of_range(self, X: pd.DataFrame) -> List[List[str]]:
        """Features outside the 1st to 99th percentile of the training data."""
        flagged = []
        for _, row in X.iterrows():
            names = []
            for name, (low, high) in self.feature_ranges.items():
                value = row[name]
                if pd.notna(value) and not (low - 1e-9 <= float(value) <= high + 1e-9):
                    names.append(name)
            flagged.append(names)
        return flagged

    # -- persistence --------------------------------------------------------

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.classifier.save_model(str(directory / "classifier.txt"))
        self.magnitude.save_model(str(directory / "magnitude.txt"))
        (directory / "model.json").write_text(json.dumps({
            "sigma": self.sigma,
            "conformal_margin_days": self.conformal_margin_days,
            "feature_ranges": self.feature_ranges,
            "features": FEATURES,
            "modes": MODES,
            "meta": self.meta,
        }, indent=2) + "\n")

    @classmethod
    def load(cls, directory: Path) -> "DelayModel":
        config = json.loads((directory / "model.json").read_text())
        if config["features"] != FEATURES:
            raise RuntimeError(
                "The saved delay model was trained on a different feature set. "
                "Run `python -m ml.train` to refresh it."
            )
        return cls(
            classifier=lgb.Booster(model_file=str(directory / "classifier.txt")),
            magnitude=lgb.Booster(model_file=str(directory / "magnitude.txt")),
            sigma=config["sigma"],
            conformal_margin_days=config["conformal_margin_days"],
            feature_ranges=config["feature_ranges"],
            meta=config["meta"],
        )


def _plain(value: Any) -> Optional[Any]:
    if isinstance(value, str):
        return value
    return None if pd.isna(value) else round(float(value), 4)
