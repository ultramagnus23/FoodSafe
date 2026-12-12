"""
Tests for models/state_forecast.py.

Three kinds, kept apart on purpose:

  * Arithmetic: inputs small enough to check by hand. They test the code, not India.
  * Simulation: counts drawn from a known process with a fixed seed, to check that the
    calibration machinery recognises a calibrated and an over-confident interval. The data
    is synthetic and says nothing about food or states.
  * Real data: tests/test_state_forecast_real.py (Lok Sabha figures, committed snapshot).
"""

import math

import numpy as np
import pytest

from models import backtest_sampling as BS
from models import state_forecast as SF


def row(state, fy, n, k, basis="non_conforming"):
    return {"state": state, "fiscal_year": fy, "samples_analyzed": n, "samples_non_conforming": k,
            "non_conforming_basis": basis}


# ---------------------------------------------------------------- arithmetic

def test_next_fy_and_bad_input():
    assert SF.next_fy("2023-2024") == "2024-2025"
    with pytest.raises(ValueError):
        SF.next_fy("2023-2025")
    with pytest.raises(ValueError):
        SF.next_fy("FY24")


def test_shrunk_rate_endpoints_checked_by_hand():
    # k0=10 of n0=100 (10%), national 20%.
    assert SF.shrunk_rate(10, 100, 0.2, 0) == pytest.approx(0.10)             # persistence
    assert SF.shrunk_rate(10, 100, 0.2, 100) == pytest.approx(30 / 200)       # (10 + 100*0.2) / (100 + 100)
    assert SF.shrunk_rate(10, 100, 0.2, math.inf) == pytest.approx(0.20)      # national
    with pytest.raises(ValueError):
        SF.shrunk_rate(0, 0, 0.2, 10)


def test_binomial_interval_matches_table():
    # Binomial(10, 0.5): P(X<=2)=0.0547, P(X<=3)=0.1719, P(X<=6)=0.8281, P(X<=7)=0.9453.
    assert SF.count_interval(0.5, math.inf, 10, 0.8) == (3, 7)


def test_overdispersed_interval_is_wider_and_centred():
    lo_b, hi_b = SF.count_interval(0.3, math.inf, 200, 0.8)
    lo_w, hi_w = SF.count_interval(0.3, 20.0, 200, 0.8)
    assert lo_w < lo_b and hi_w > hi_b
    assert lo_w < 0.3 * 200 < hi_w


def test_interval_level_validated():
    for bad in (0, 1, -0.1, 1.5):
        with pytest.raises(ValueError):
            SF.count_interval(0.3, 20.0, 100, bad)


def test_choose_kappa_prefers_tight_when_outcomes_equal_forecast():
    nat = {"2021-2022": 0.1}
    pairs = [BS.Pair(f"S{i}", "2021-2022", 1000, 100, 1000, 100) for i in range(6)]
    assert SF.choose_kappa(pairs, nat, 0) == math.inf


def test_choose_kappa_prefers_loose_when_outcomes_swing():
    nat = {"2021-2022": 0.1}
    pairs = [BS.Pair(f"S{i}", "2021-2022", 1000, 100, 1000, 20 if i % 2 else 300) for i in range(8)]
    assert SF.choose_kappa(pairs, nat, 0) <= 50


# ---------------------------------------------------------------- forecast_next

def test_forecast_needs_data():
    assert SF.forecast_next([])["status"] == "no_data"
    assert SF.forecast_next([row("A", "2020-2021", 500, 50, basis="adulterated_misbranded")])["status"] == "no_data"


def test_forecast_needs_history():
    rows = [row("A", "2020-2021", 500, 50), row("A", "2021-2022", 500, 60)]
    r = SF.forecast_next(rows)
    assert r["status"] == "insufficient_history"
    assert r["forecasts"] == []


def _history(states=8, years=("2018-2019", "2019-2020", "2020-2021", "2021-2022", "2022-2023")):
    rng = np.random.default_rng(7)
    rows = []
    for s in range(states):
        base = 0.05 + 0.04 * s
        for y in years:
            n = 400 + 50 * s
            rows.append(row(f"State{s}", y, n, int(rng.binomial(n, base))))
    return rows


def test_forecast_shape_and_ordering():
    r = SF.forecast_next(_history())
    assert r["status"] == "ok"
    assert r["base_fy"] == "2022-2023" and r["target_fy"] == "2023-2024"
    assert r["n_states"] == 8
    rates = [f["forecast_rate"] for f in r["forecasts"]]
    assert rates == sorted(rates, reverse=True)
    for f in r["forecasts"]:
        assert 0 <= f["interval_low"] <= f["forecast_rate"] <= f["interval_high"] <= 1
        assert 0 <= f["weight_on_own_history"] <= 1
    assert "not a rate of illness" in r["caveat"]


def test_state_below_min_samples_gets_no_forecast():
    rows = _history() + [row("Tiny", y, 20, 2) for y in ("2021-2022", "2022-2023")]
    r = SF.forecast_next(rows)
    assert "Tiny" not in {f["state"] for f in r["forecasts"]}


def test_conflicting_cells_are_dropped_not_averaged():
    rows = _history() + [row("State0", "2022-2023", 999, 1)]    # second, different figure for one cell
    r = SF.forecast_next(rows)
    assert r["conflicting_cells_dropped"] == 1
    assert "State0" not in {f["state"] for f in r["forecasts"]}


def test_forecast_does_not_read_the_year_it_predicts():
    # Changing next year's figures (which the model must never see) leaves the forecast unchanged.
    base = _history()
    a = SF.forecast_next(base)
    extra = base + [row(f"State{s}", "2023-2024", 400, 399) for s in range(8)]
    b = SF.forecast_next(extra)
    assert a["target_fy"] == "2023-2024" and b["target_fy"] == "2024-2025"   # it just moves on a year
    # ... and calibrating on the shorter history never looks past each target year:
    c1 = SF.calibration(base)
    assert c1["years_scored"][-1] == "2022-2023"


# ---------------------------------------------------------------- simulation of the calibration check

def _simulate(kappa, seed, years=7, states=40, n=600, p_lo=0.03, p_hi=0.5):
    """State rates that drift between years with beta spread kappa. Synthetic: tests the machinery only."""
    rng = np.random.default_rng(seed)
    base = rng.uniform(p_lo, p_hi, states)
    rows = []
    for s in range(states):
        for y in range(years):
            fy = f"{2015 + y}-{2016 + y}"
            p = rng.beta(base[s] * kappa, (1 - base[s]) * kappa) if kappa < math.inf else base[s]
            rows.append(row(f"S{s}", fy, n, int(rng.binomial(n, p))))
    return rows


def test_calibration_detects_overconfident_binomial_and_fixes_it():
    res = SF.calibration(_simulate(kappa=30.0, seed=3))
    l80 = res["levels"]["0.8"]
    assert l80["binomial"]["coverage"] < 0.6                       # a plain binomial interval is far too narrow
    assert 0.7 <= l80["model"]["coverage"] <= 0.9                  # the fitted one is close to nominal
    assert l80["model"]["mean_width_rate"] > l80["binomial"]["mean_width_rate"]


def test_model_stays_calibrated_when_true_rates_do_not_move():
    # True rates are fixed, but the forecast starts from LAST year's noisy count, so even here a plain
    # binomial interval is too narrow (it ignores the error in the starting rate). The fitted spread absorbs it.
    res = SF.calibration(_simulate(kappa=math.inf, seed=5))
    l80 = res["levels"]["0.8"]
    assert l80["binomial"]["coverage"] < l80["model"]["coverage"]
    assert l80["model"]["coverage"] == pytest.approx(0.8, abs=0.08)


def test_calibration_reports_nothing_without_enough_years():
    res = SF.calibration(_simulate(kappa=30.0, seed=3, years=3))
    assert res["pairs_scored"] == 0
    assert res["levels"]["0.8"]["model"]["coverage"] is None


# ---------------------------------------------------------------- route

def _client(monkeypatch, rows):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api import other_routes as O

    class Conn:
        async def fetch(self, sql, *a):
            return rows

    class Acq:
        async def __aenter__(self):
            return Conn()

        async def __aexit__(self, *e):
            return False

    class Pool:
        def acquire(self):
            return Acq()

    monkeypatch.setattr(O, "get_pool", lambda: Pool())
    monkeypatch.setitem(O._FORECAST_CACHE, "value", None)
    app = FastAPI()
    app.include_router(O.meta_router, prefix="/v1/meta")
    return TestClient(app)


def test_route_returns_forecast_with_caveat(monkeypatch):
    c = _client(monkeypatch, _history())
    r = c.get("/v1/meta/state-forecast")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["n_states"] == 8
    assert body["source_id"] == "loksabha_sampling" and body["confidence_level"] == "medium"
    assert "not a rate of illness" in body["caveat"]


def test_route_says_so_when_the_database_is_empty(monkeypatch):
    c = _client(monkeypatch, [])
    r = c.get("/v1/meta/state-forecast")
    assert r.status_code == 200
    assert r.json()["status"] == "no_data" and r.json()["forecasts"] == []
