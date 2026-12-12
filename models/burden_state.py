"""
State-level aflatoxin burden with the plausibility and sensitivity checks of the research plan (section 8.3).

models/burden_engine.py does the arithmetic for one population. This module is the layer above it:

  * state_burden()    runs the engine once per state and attaches a plausibility verdict
  * plausibility()    attributable cases must stay below the state's total liver-cancer cases
                      (check 3). A violation means the inputs or the model are wrong, and says so.
  * consistency()     the national total against a published range and a global total (check 2)
  * sensitivity()     which input's uncertainty drives the width of the interval: each input's
                      spread is halved in turn and the shrinkage of the 95% interval is reported
                      (check 4, the value-of-information measure used for RQ5)

Nothing here supplies data. Every distribution, population and observed-incidence figure is an
argument, so a caller has to bring it from a real source. A state with no inputs is skipped, not guessed.
tests/test_burden_state.py exercises it on small made-up inputs, which test the arithmetic and the
checks, not India.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Optional, Sequence

from models import burden_engine as B

MODEL_VERSION = "burden-state-1.0"
INPUT_NAMES = ("concentration", "intake", "body_weight", "hbsag", "potency")


@dataclass(frozen=True)
class StateInputs:
    """Everything the engine needs for one state. total_liver_cancer_cases is the observed
    annual count (registry or GBD) used only for the plausibility bound; it is not an engine input."""

    state: str
    population: float
    foods: Sequence[tuple[str, str, B.Dist, B.Dist]]
    body_weight_kg: B.Dist
    hbsag_prevalence: B.Dist
    total_liver_cancer_cases: Optional[float] = None
    potency: B.Potency = B.AFLATOXIN_B1_JECFA_2016


def narrow(d: B.Dist, factor: float = 0.5) -> B.Dist:
    """The same distribution with its spread multiplied by factor (centre kept). A fixed value is unchanged."""
    if not 0 < factor <= 1:
        raise ValueError("factor must be in (0, 1]")
    if d.kind == "fixed":
        return d
    if d.kind == "uniform":
        mid, half = (d.a + d.b) / 2, (d.b - d.a) / 2 * factor
        return B.Dist("uniform", mid - half, mid + half)
    if d.kind == "lognormal":                       # median a, geometric SD b: shrink the log-scale spread
        return B.Dist("lognormal", d.a, math.exp(math.log(d.b) * factor))
    if d.kind == "triangular":                      # low a, high b, mode m: pull the ends toward the mode
        return B.Dist("triangular", d.m - (d.m - d.a) * factor, d.m + (d.b - d.m) * factor, d.m)
    raise ValueError(f"unknown distribution {d.kind!r}")


def _to_engine(s: StateInputs) -> B.BurdenInputs:
    return B.BurdenInputs(foods=list(s.foods), body_weight_kg=s.body_weight_kg,
                          hbsag_prevalence=s.hbsag_prevalence, population=s.population, potency=s.potency)


def plausibility(median: float, p97_5: float, total: Optional[float]) -> dict:
    """Check 3. Attributable cases cannot exceed all cases. 'median_exceeds' is a failure of the model or
    its inputs; 'upper_exceeds' means the interval reaches past the bound and the estimate is weak."""
    if total is None:
        return {"status": "no_bound", "attributable_fraction": None,
                "note": "no observed liver-cancer total supplied for this state, so the bound is not checked"}
    if total <= 0:
        raise ValueError("total_liver_cancer_cases must be positive")
    frac = median / total
    if median > total:
        status = "median_exceeds"
    elif p97_5 > total:
        status = "upper_exceeds"
    else:
        status = "ok"
    return {"status": status, "attributable_fraction": frac, "total_liver_cancer_cases": total}


def state_burden(states: Sequence[StateInputs], draws: int = 5_000, seed: int = 20261212) -> list[dict]:
    out = []
    for s in states:
        if not s.foods:
            out.append({"state": s.state, "status": "skipped", "reason": "no food concentration and intake inputs"})
            continue
        r = B.simulate(_to_engine(s), draws=draws, seed=seed)
        out.append({
            "state": s.state, "status": "estimated", "model_version": MODEL_VERSION,
            "cases_median": r.cases_median, "cases_p2_5": r.cases_p2_5, "cases_p97_5": r.cases_p97_5,
            "incidence_median_per_100k": r.incidence_median_per_100k,
            "exposure_median_ng_per_kg_bw_day": r.exposure_median_ng, "margin_of_exposure_median": r.moe_median,
            "moe_concern": r.moe_median is not None and r.moe_median < B.MOE_CONCERN,
            "plausibility": plausibility(r.cases_median, r.cases_p97_5, s.total_liver_cancer_cases),
            "potency_source": r.potency_source,
        })
    return out


def consistency(national_median: float, published_low: float, published_high: float,
                global_total: Optional[float] = None) -> dict:
    """Check 2: is the national estimate inside a published range, and a plausible share of the global total?"""
    if published_low > published_high:
        raise ValueError("published_low must not exceed published_high")
    res = {"inside_published_range": published_low <= national_median <= published_high,
           "published_range": [published_low, published_high]}
    if global_total is not None:
        res["share_of_global"] = national_median / global_total
        res["below_global_total"] = national_median < global_total
    return res


def _width(s: StateInputs, draws: int, seed: int) -> float:
    r = B.simulate(_to_engine(s), draws=draws, seed=seed)
    return r.cases_p97_5 - r.cases_p2_5


def _halved(s: StateInputs, name: str, factor: float) -> StateInputs:
    if name == "concentration":
        return replace(s, foods=[(f, h, narrow(c, factor), g) for f, h, c, g in s.foods])
    if name == "intake":
        return replace(s, foods=[(f, h, c, narrow(g, factor)) for f, h, c, g in s.foods])
    if name == "body_weight":
        return replace(s, body_weight_kg=narrow(s.body_weight_kg, factor))
    if name == "hbsag":
        return replace(s, hbsag_prevalence=narrow(s.hbsag_prevalence, factor))
    if name == "potency":
        p = s.potency
        tight = {k: p.central[k] + (p.upper[k] - p.central[k]) * factor for k in p.central}
        return replace(s, potency=B.Potency(p.hazard_key, p.outcome, p.icd10, p.central, tight, p.source, p.url))
    raise ValueError(f"unknown input {name!r}")


def sensitivity(s: StateInputs, draws: int = 4_000, seed: int = 20261212, factor: float = 0.5) -> list[dict]:
    """Value of information per input: how much narrower the 95% interval gets if that input's
    spread is cut to `factor` of its current size. Same seed for every run, so differences are the
    input's, not sampling noise. Sorted most influential first."""
    base = _width(s, draws, seed)
    rows = []
    for name in INPUT_NAMES:
        w = _width(_halved(s, name, factor), draws, seed)
        rows.append({"input": name, "interval_width": w,
                     "width_reduction": 0.0 if base == 0 else (base - w) / base})
    return sorted(rows, key=lambda r: r["width_reduction"], reverse=True)
