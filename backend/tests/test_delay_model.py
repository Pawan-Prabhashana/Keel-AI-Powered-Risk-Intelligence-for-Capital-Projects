"""The delay model: no leakage, sensible behaviour, honest artifacts."""

import numpy as np
import pandas as pd
import pytest

from ml import predictor
from ml.features import FEATURES, build_features
from ml.model import DelayModel, logit


def history(rows):
    return pd.DataFrame(rows, columns=[
        "supplier", "destination", "mode", "via_hub", "scheduled", "delivered"])


def target(**overrides):
    row = {"supplier": "A", "destination": "X", "mode": "ocean", "via_hub": 0,
           "ordered": "2025-01-01", "scheduled": "2025-07-01", "value_usd": 1e6,
           "weight_kg": 1e4, "lines": 1, "as_of": "2025-06-01"}
    return pd.DataFrame([{**row, **overrides}])


ON_TIME = ("A", "X", "ocean", 0, "2025-03-01", "2025-03-01")
LATE = ("A", "X", "ocean", 0, "2025-04-01", "2025-04-21")


def test_history_is_read_from_the_trailing_year():
    X = build_features(target(), history([ON_TIME, LATE]))
    assert list(X.columns) == FEATURES
    assert X["supplier_volume"][0] == pytest.approx(np.log1p(2))
    assert X["supplier_mean_delay"][0] > 0


def test_outcomes_after_the_forecast_date_are_invisible():
    """A delivery completed after as_of must not change a single feature."""
    future = ("A", "X", "ocean", 0, "2025-05-20", "2025-06-02")
    before = build_features(target(), history([ON_TIME, LATE]))
    after = build_features(target(), history([ON_TIME, LATE, future]))
    pd.testing.assert_frame_equal(before, after)


def test_features_do_not_depend_on_history_order():
    rows = [ON_TIME, LATE, ("B", "X", "air", 0, "2025-05-01", "2025-05-09")]
    pd.testing.assert_frame_equal(
        build_features(target(), history(rows)), build_features(target(), history(rows[::-1])))


def test_an_unknown_supplier_falls_back_to_the_network():
    X = build_features(target(supplier="new", destination="new", mode="air"), history([LATE]))
    assert X["supplier_late_rate"][0] == pytest.approx(X["network_late_rate"][0])


def test_no_history_at_all_still_gives_features():
    X = build_features(target(), history([]))
    assert X["network_late_rate"][0] == pytest.approx(0.1)
    assert X.drop(columns="mode").notna().all().all()


def test_a_worse_record_never_lowers_the_risk():
    model = predictor.get_model()
    rates = []
    for late in range(0, 13, 3):
        rows = [LATE] * late + [ON_TIME] * (12 - late)
        rates.append(model.predict_late(build_features(target(), history(rows)))[0])
    assert rates == sorted(rates) and rates[-1] > rates[0]


def test_hurdle_quantiles():
    model = predictor.get_model()
    p, mu = np.array([0.2, 0.2]), np.array([2.0, 2.0])
    assert model.quantile_days(p, mu, 0.5)[0] == 0          # most arrive on time
    assert model.quantile_days(p, mu, 0.95)[0] > model.quantile_days(p, mu, 0.85)[0] > 0


def test_contributions_add_up_to_the_score():
    """TreeSHAP is exact, so the parts must rebuild the prediction."""
    model = predictor.get_model()
    X = build_features(target(), history([LATE] * 4 + [ON_TIME] * 6))
    parts = sum(c["contribution"] for c in model.explain(X, top=len(FEATURES))[0])
    base = 0.5 * model.classifier.predict(X, pred_contrib=True)[0][-1]
    network = 0.5 * logit(X["network_late_rate"].to_numpy())[0]
    assert parts + base + network == pytest.approx(logit(model.predict_late(X))[0], abs=0.01)


def test_unusual_inputs_are_flagged():
    model = predictor.get_model()
    normal = build_features(target(), history([ON_TIME] * 5))
    odd = build_features(target(value_usd=5e10), history([ON_TIME] * 5))
    assert "log_value" not in model.out_of_range(normal)[0]
    assert "log_value" in model.out_of_range(odd)[0]


def test_a_model_from_another_feature_set_is_refused(tmp_path):
    predictor.get_model().save(tmp_path)
    config = tmp_path / "model.json"
    config.write_text(config.read_text().replace('"lead_time_days",', '"lead_time",', 1))
    with pytest.raises(RuntimeError, match="different feature set"):
        DelayModel.load(tmp_path)


def test_shipped_metrics_beat_every_baseline():
    metrics = predictor.get_metrics()
    for baseline in metrics["baselines"].values():
        assert metrics["model"]["roc_auc"] > baseline["roc_auc"]
        assert metrics["model"]["brier"] < baseline["brier"]
    assert metrics["gain_over_lane_record"]["roc_auc"]["low"] > 0
    assert metrics["delay_bound"]["conformal_coverage"] >= 0.88
