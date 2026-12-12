"""
State forecast: the occurrence layer of the prediction engine.

Question answered: for each State/UT, what share of sampled food will be found
non-conforming next fiscal year, and how sure are we?

Data (all real): `state_sampling_annual`, State/UT x fiscal-year counts of samples analysed (n)
and found non-conforming (k), from Lok Sabha written answers (docs/LOKSABHA_SAMPLING.md).

Model (two parameters, both chosen only from years BEFORE the one being predicted):

  1. Shrunk rate     p = (k0 + m * national0) / (n0 + m)
     last year's state rate pulled toward last year's national rate; m is the prior strength
     (m = 0 is persistence, m = infinity is the national rate). This is the form models/backtest_sampling.py
     tested against persistence and the national baseline.
  2. Year-to-year spread. Next year's realised count is Beta-Binomial(n1; p*kappa, (1-p)*kappa).
     A plain binomial interval assumes the true rate stands still between years, which it does not, so
     its intervals are too narrow. kappa is the concentration: small kappa = rates move a lot between years.
     It is chosen on earlier years by maximum likelihood; calibration() then reports whether the resulting
     intervals really cover the outcome as often as they claim.

What this is not: a forecast of illness, and not a forecast of contamination in food as eaten. Samples are
chosen by inspectors, "non-conforming" is not "unsafe", and a state's rate is partly its enforcement
practice (docs/BACKTEST_SAMPLING.md). It is the occurrence input the dose-response layer
(models/burden_engine.py) will need once state occurrence data exists, and the first piece of the
engine that is fitted to data and scored against what happened.

Run: python -m models.state_forecast [--json]
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from typing import Iterable, Optional

import numpy as np
from scipy import stats

from models import backtest_sampling as BS

MODEL_VERSION = "state-forecast-1.0"
KAPPA_GRID = (10.0, 20.0, 50.0, 100.0, 200.0, 500.0, 1000.0, 5000.0, math.inf)
MIN_TRAIN_YEARS = 2          # earlier target years needed before a year can be scored
LEVELS = (0.5, 0.8)


def next_fy(fy: str) -> str:
    m = BS._FY_RE.match(fy)
    if not m:
        raise ValueError(f"bad fiscal year {fy!r}")
    a, b = int(m.group(1)), int(m.group(2))
    if b != a + 1:
        raise ValueError(f"not a consecutive fiscal year: {fy!r}")
    return f"{a + 1}-{b + 1}"


def shrunk_rate(k0: int, n0: int, national0: float, m: float) -> float:
    if n0 <= 0:
        raise ValueError("n0 must be positive")
    return BS.forecast(BS.Pair("", "", n0, k0, 0, 0), national0, m)


def _alpha_beta(p: float, kappa: float) -> tuple[float, float]:
    return p * kappa, (1.0 - p) * kappa


def count_interval(p: float, kappa: float, n: int, level: float) -> tuple[int, int]:
    """Central `level` interval for the count out of n. kappa = inf is the plain binomial."""
    if not 0 < level < 1:
        raise ValueError("level must be in (0, 1)")
    lo_q, hi_q = (1 - level) / 2, 1 - (1 - level) / 2
    if math.isinf(kappa):
        d = stats.binom(n, p)
    else:
        a, b = _alpha_beta(p, kappa)
        d = stats.betabinom(n, a, b)
    return int(d.ppf(lo_q)), int(d.ppf(hi_q))


def loglik(pairs: list[BS.Pair], national0_by_year: dict[str, float], m: float, kappa: float) -> float:
    """Total log-likelihood of the realised counts under the model."""
    tot = 0.0
    for p in pairs:
        pr = BS.forecast(p, national0_by_year[p.fy], m)
        if math.isinf(kappa):
            tot += stats.binom.logpmf(p.k1, p.n1, pr)
        else:
            a, b = _alpha_beta(pr, kappa)
            tot += stats.betabinom.logpmf(p.k1, p.n1, a, b)
    return float(tot)


def choose_kappa(train: list[BS.Pair], national0_by_year: dict[str, float], m: float) -> float:
    """Grid value maximising the training likelihood. Ties go to the larger kappa (narrower, so the
    calibration check, not the tie-break, decides whether it is too narrow)."""
    best_k, best = None, -math.inf
    for kappa in KAPPA_GRID:
        ll = loglik(train, national0_by_year, m, kappa)
        if ll > best + 1e-9 or (abs(ll - best) <= 1e-9 and (best_k is None or kappa > best_k)):
            best_k, best = kappa, ll
    return best_k


def _national0(panel: dict, pairs: Iterable[BS.Pair], min_n: int) -> dict[str, float]:
    out = {}
    for fy in {p.fy for p in pairs}:
        v = BS.national_rate_prev(panel, fy, min_n)
        if v is not None:
            out[fy] = v
    return out


def fit(panel: dict, pairs: list[BS.Pair], national0_by_year: dict[str, float]) -> tuple[float, float]:
    """(m, kappa) from the given pairs only."""
    m = BS.choose_m(pairs, national0_by_year)
    return m, choose_kappa(pairs, national0_by_year, m)


# ---------------------------------------------------------------- calibration (rolling origin)

def calibration(rows: Iterable[dict], min_n: int = BS.MIN_N) -> dict:
    """Score the intervals the way they will be used: each year is predicted with parameters fitted on
    EARLIER years only, then compared with what the Lok Sabha figures say happened. Reports, per
    nominal level, the share of outcomes inside the interval for the fitted model and for the plain
    binomial, with a Wilson 95% interval on that share. A calibrated model's share matches its level."""
    panel, conflicts = BS.build_panel(rows)
    pairs = BS.make_pairs(panel, min_n)
    nat = _national0(panel, pairs, min_n)
    pairs = [p for p in pairs if p.fy in nat]
    by_year = BS._by_year(pairs)
    years = list(by_year)

    hits = {lvl: {"model": 0, "binomial": 0} for lvl in LEVELS}
    width = {lvl: {"model": [], "binomial": []} for lvl in LEVELS}
    n_scored, per_year = 0, []
    for i, fy in enumerate(years):
        train = [p for y in years[:i] for p in by_year[y]]
        if len(years[:i]) < MIN_TRAIN_YEARS:
            continue
        m, kappa = fit(panel, train, nat)
        for p in by_year[fy]:
            pr = BS.forecast(p, nat[fy], m)
            n_scored += 1
            for lvl in LEVELS:
                for name, kap in (("model", kappa), ("binomial", math.inf)):
                    lo, hi = count_interval(pr, kap, p.n1, lvl)
                    hits[lvl][name] += int(lo <= p.k1 <= hi)
                    width[lvl][name].append((hi - lo) / p.n1)
        per_year.append({"fy": fy, "pairs": len(by_year[fy]), "m": m, "kappa": kappa})

    def wilson(h: int, n: int, z: float = 1.96) -> list[float]:
        if n == 0:
            return [float("nan"), float("nan")]
        ph = h / n
        d = 1 + z * z / n
        c = ph + z * z / (2 * n)
        r = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n))
        return [(c - r) / d, (c + r) / d]

    result = {"model_version": MODEL_VERSION, "panel_cells": len(panel), "conflicting_cells_dropped": len(conflicts),
              "pairs_scored": n_scored, "years_scored": [y["fy"] for y in per_year], "fits": per_year, "levels": {}}
    for lvl in LEVELS:
        result["levels"][str(lvl)] = {
            name: {"coverage": (hits[lvl][name] / n_scored) if n_scored else None,
                   "coverage_ci95": wilson(hits[lvl][name], n_scored),
                   "mean_width_rate": float(np.mean(width[lvl][name])) if width[lvl][name] else None}
            for name in ("model", "binomial")}
    return result


# ---------------------------------------------------------------- forecast

def forecast_next(rows: Iterable[dict], min_n: int = BS.MIN_N, level: float = 0.8) -> dict:
    """Forecast every State/UT that has a usable cell in the latest fiscal year of the data.
    Parameters are fitted on every consecutive-year pair the data holds."""
    panel, conflicts = BS.build_panel(rows)
    if not panel:
        return {"status": "no_data", "model_version": MODEL_VERSION, "forecasts": [],
                "note": "state_sampling_annual has no non_conforming rows"}
    pairs = BS.make_pairs(panel, min_n)
    nat = _national0(panel, pairs, min_n)
    pairs = [p for p in pairs if p.fy in nat]
    years = sorted({fy for (_, fy) in panel})
    base_fy = years[-1]
    target = next_fy(base_fy)

    nat_base = BS.national_rate_prev(panel, target, min_n)
    if nat_base is None:
        return {"status": "no_data", "model_version": MODEL_VERSION, "forecasts": [],
                "note": f"no state has at least {min_n} samples in {base_fy}"}
    if len({p.fy for p in pairs}) < MIN_TRAIN_YEARS:
        return {"status": "insufficient_history", "model_version": MODEL_VERSION, "forecasts": [],
                "note": (f"needs {MIN_TRAIN_YEARS} fiscal years of consecutive-year pairs to fit the "
                         f"model; the data has {len({p.fy for p in pairs})}")}
    m, kappa = fit(panel, pairs, nat)

    out = []
    for (state, fy), (n0, k0) in sorted(panel.items()):
        if fy != base_fy or n0 < min_n:
            continue
        p = shrunk_rate(k0, n0, nat_base, m)
        lo, hi = count_interval(p, kappa, n0, level)
        out.append({
            "state": state, "base_fy": base_fy, "target_fy": target, "n_base": n0, "k_base": k0,
            "observed_rate_base": k0 / n0, "forecast_rate": p,
            "interval_level": level, "interval_low": lo / n0, "interval_high": hi / n0,
            "weight_on_own_history": (n0 / (n0 + m)) if not math.isinf(m) else 0.0,
        })
    out.sort(key=lambda r: r["forecast_rate"], reverse=True)
    return {"status": "ok", "model_version": MODEL_VERSION, "base_fy": base_fy, "target_fy": target,
            "national_rate_base": nat_base, "m": m, "kappa": kappa, "n_states": len(out),
            "conflicting_cells_dropped": len(conflicts), "forecasts": out,
            "caveat": ("Share of inspector-sampled food found non-conforming, not a rate of illness or of unsafe "
                       "food. Interval assumes the state samples about as many foods as in the base year.")}


def _json_safe(o):
    if isinstance(o, float) and (math.isinf(o) or math.isnan(o)):
        return None
    if isinstance(o, dict):
        return {k: _json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_json_safe(v) for v in o]
    return o


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--calibration", action="store_true", help="score the intervals on past years instead")
    args = ap.parse_args()
    rows = BS._load_rows()
    res = calibration(rows) if args.calibration else forecast_next(rows)
    if args.json:
        print(json.dumps(_json_safe(res), indent=2))
        return
    if args.calibration:
        print(f"pairs scored: {res['pairs_scored']} over {res['years_scored']}")
        for lvl, d in res["levels"].items():
            for name, v in d.items():
                if v["coverage"] is None:
                    continue
                lo, hi = v["coverage_ci95"]
                print(f"  nominal {float(lvl):.0%}  {name:9s} covered {v['coverage']:.0%} [{lo:.0%}, {hi:.0%}]  "
                      f"mean width {v['mean_width_rate']:.3f}")
        return
    if res["status"] != "ok":
        print(res["status"], "-", res.get("note"))
        return
    print(f"{res['base_fy']} -> {res['target_fy']}  national {res['national_rate_base']:.3f}  m={res['m']} kappa={res['kappa']}")
    for f in res["forecasts"]:
        print(f"  {f['state']:32s} {f['observed_rate_base']:.3f} -> {f['forecast_rate']:.3f} "
              f"[{f['interval_low']:.3f}, {f['interval_high']:.3f}]")


if __name__ == "__main__":
    main()
