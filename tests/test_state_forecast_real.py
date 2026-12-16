"""
Real-data check of models/state_forecast.py.

Data: data/state_sampling_snapshot.json, the 539 unmodified rows the Lok Sabha sampling ingest
(pipeline/sources/loksabha_sampling.py) produced on 2026-12-13, identical in count to production.
Nothing here is synthetic.

The coverage criteria were fixed BEFORE the first run on this data, so those thresholds were not tuned
to the result (the last two tests were written after seeing the forecast and only pin it): the fitted model's 80% interval must contain the outcome at least 70% of the time
(binomial intervals are expected to fail badly, and must), and the 80% level must not be
under-covered beyond the sampling error of the check itself.
"""

import json
from pathlib import Path

import pytest

from models import state_forecast as SF

SNAP = Path(__file__).resolve().parent.parent / "data" / "state_sampling_snapshot.json"


@pytest.fixture(scope="module")
def rows():
    d = json.loads(SNAP.read_text(encoding="utf-8"))
    assert len(d["rows"]) == 539
    return d["rows"]


@pytest.fixture(scope="module")
def cal(rows):
    return SF.calibration(rows)


def test_enough_history_was_scored(cal):
    assert cal["pairs_scored"] >= 100
    assert len(cal["years_scored"]) >= 4


def test_model_intervals_hold_the_outcome_at_80_percent(cal):
    l80 = cal["levels"]["0.8"]
    assert l80["model"]["coverage"] >= 0.70
    assert l80["model"]["coverage_ci95"][1] >= 0.80        # the check cannot rule out nominal coverage or better


def test_plain_binomial_intervals_are_far_too_narrow(cal):
    l80 = cal["levels"]["0.8"]
    assert l80["binomial"]["coverage"] < 0.30
    assert l80["model"]["mean_width_rate"] > 3 * l80["binomial"]["mean_width_rate"]


def test_forecast_for_next_year(rows):
    r = SF.forecast_next(rows)
    assert r["status"] == "ok"
    assert r["target_fy"] == SF.next_fy(r["base_fy"])
    assert r["n_states"] >= 25
    top = r["forecasts"][0]
    assert top["state"] == "Uttar Pradesh"                  # the highest sampled rate in the Parliament figures every year
    for f in r["forecasts"]:
        assert f["interval_low"] <= f["forecast_rate"] <= f["interval_high"]


def test_forecast_is_close_to_last_year_not_a_new_ranking(rows):
    # Documented finding (docs/BACKTEST_SAMPLING.md): nothing beat persistence. The forecast should
    # stay near each state's last observed rate; this guards against the shrinkage drifting to the mean.
    r = SF.forecast_next(rows)
    gaps = [abs(f["forecast_rate"] - f["observed_rate_base"]) for f in r["forecasts"]]
    assert sorted(gaps)[len(gaps) // 2] < 0.03
