"""
Disease scenarios from the measured results in EU RASFF notifications, using the
JECFA-based engine in models/burden_engine.py.

Input: rasff_hazards rows with an exact measured result ('=' qualifier, mg/kg or
ug/kg) for food of Indian origin, joined to the commodity named in the product and to
national adult intake (icmr_consumption). Censored ('<', '>'), unitless and mg/l
results are not exposure data and are left out.

  * aflatoxin B1 / M1 -> burden_engine.simulate (JECFA 2016 potency, HBsAg-weighted):
    cases per year, incidence, margin of exposure, with Monte Carlo bounds.
  * hazards with a reference value in dose_response_params (lead, cadmium, ochratoxin A)
    -> hazard quotient at the median and 95th-percentile measured concentration.

READ THIS BEFORE USING A NUMBER: RASFF lists consignments EU authorities flagged, so the
measured values are biased high, and the whole population is assumed to eat the national
average amount of that one commodity at that concentration. Each row is a scenario ("if
the diet held this much"), never a count of illness in India. `basis` says so on every row.

Run: python -m models.rasff_burden [--origin IN] [--min-measured 5]
"""

from __future__ import annotations

import argparse
import logging
import math
import re
from typing import Mapping, Optional, Sequence

from models import burden_engine as B
from models.dietary_exposure import BODYWEIGHT_KG

logger = logging.getLogger("foodsafe.models.rasff_burden")

MODEL_VERSION = "rasff-burden-1.0"
MIN_MEASURED = 5
UNIT_TO_UG_PER_KG = {"mg/kg": 1000.0, "ug/kg": 1.0}
CANCER_HAZARDS = {"aflatoxin_b1", "aflatoxin_m1"}

# Inputs the engine needs that the database does not hold. Both are published figures.
# HBsAg: Batham et al. 2007 (Indian J Pediatr / meta-analysis) 2.4% non-tribal; population-weighted
# recalculation 3.07% non-tribal, 3.70% overall (chronic carrier rate 2.96%).
HBSAG_PREVALENCE = B.Dist("triangular", 0.024, 0.037, 0.0296)
HBSAG_SOURCE = "Batham et al. 2007 meta-analysis of HBsAg prevalence in India (2.4%-3.7%, mode 2.96%)"
# UN World Population Prospects 2024, India mid-2024: about 1.45 billion.
INDIA_POPULATION = 1.45e9
POPULATION_SOURCE = "UN World Population Prospects 2024 (India, ~1.45 billion)"

BASIS = ("Scenario from EU RASFF-flagged consignments (biased high), applied to national adult intake of "
         "this one commodity. Not an estimate of illness in India.")


def to_ug_per_kg(value, unit: Optional[str]) -> Optional[float]:
    f = UNIT_TO_UG_PER_KG.get((unit or "").strip().lower())
    return None if f is None or value is None else float(value) * f


def match_commodity(product_name: Optional[str], commodities: Sequence[tuple[int, str, Sequence[str]]]) -> Optional[int]:
    """Commodity id named in a product description, or None if none or more than one is named.
    commodities: (id, name_canonical, aliases). Whole-word match on the name or an alias."""
    text = (product_name or "").lower().replace("_", " ")
    hits = set()
    for cid, name, aliases in commodities:
        for term in [name, *(aliases or [])]:
            t = (term or "").lower().replace("_", " ").strip()
            if len(t) >= 3 and re.search(rf"(?<![a-z]){re.escape(t)}s?(?![a-z])", text):
                hits.add(cid)
    return next(iter(hits)) if len(hits) == 1 else None


def _quantile(xs: Sequence[float], q: float) -> float:
    s = sorted(xs)
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def concentration_dist(values: Sequence[float]) -> B.Dist:
    """Lognormal fitted to the measured values (median, geometric SD); fixed if they do not vary."""
    logs = [math.log(v) for v in values]
    mean = sum(logs) / len(logs)
    sd = math.sqrt(sum((x - mean) ** 2 for x in logs) / (len(logs) - 1))
    return B.Dist("fixed", math.exp(mean)) if sd < 1e-6 else B.Dist("lognormal", math.exp(mean), math.exp(sd))


def estimate_cancer(hazard_key: str, commodity: str, values_ug_kg: Sequence[float], grams_per_day: float,
                    draws: int = 5000) -> dict:
    bw = BODYWEIGHT_KG["adult"]
    s = B.simulate(B.BurdenInputs(
        foods=[(commodity, hazard_key, concentration_dist(values_ug_kg), B.Dist("fixed", grams_per_day))],
        body_weight_kg=B.Dist("fixed", bw), hbsag_prevalence=HBSAG_PREVALENCE, population=INDIA_POPULATION),
        draws=draws)
    return {"method": "jecfa_cancer_potency", "exposure_median_ng_per_kg_bw_day": s.exposure_median_ng,
            "incidence_median_per_100k": s.incidence_median_per_100k, "cases_per_year_median": s.cases_median,
            "cases_per_year_p2_5": s.cases_p2_5, "cases_per_year_p97_5": s.cases_p97_5,
            "margin_of_exposure_median": s.moe_median,
            "potency_source": f"{s.potency_source}; {HBSAG_SOURCE}; {POPULATION_SOURCE}"}


def estimate_threshold(values_ug_kg: Sequence[float], grams_per_day: float,
                       ref_ug_per_kg_bw_day: float, ref_label: str) -> dict:
    bw = BODYWEIGHT_KG["adult"]

    def intake(c):      # µg/kg x g/day / 1000 = µg/day; / kg bw
        return c * grams_per_day / 1000.0 / bw
    med, p95 = _quantile(values_ug_kg, 0.5), _quantile(values_ug_kg, 0.95)
    return {"method": "reference_point_hq", "exposure_median_ng_per_kg_bw_day": intake(med) * 1000.0,
            "hazard_quotient_median": B.hazard_quotient(intake(med), ref_ug_per_kg_bw_day),
            "hazard_quotient_p95": B.hazard_quotient(intake(p95), ref_ug_per_kg_bw_day),
            "reference_ug_per_kg_bw_day": ref_ug_per_kg_bw_day, "reference_label": ref_label}


def build(rows: Sequence[tuple], commodities, intake: Mapping[int, float], refs: Mapping[str, tuple[float, str]],
          min_measured: int = MIN_MEASURED) -> tuple[list[dict], dict]:
    """rows: (hazard_key, product_name, result_value, result_unit). Returns (estimates, skip counts)."""
    names = {c[0]: c[1] for c in commodities}
    groups: dict[tuple[str, int], list[float]] = {}
    skipped: dict[str, int] = {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1
    for key, product, value, unit in rows:
        if key not in CANCER_HAZARDS and key not in refs:
            continue
        v = to_ug_per_kg(value, unit)
        if v is None or v <= 0:
            skip("not_a_positive_mass_fraction")
            continue
        cid = match_commodity(product, commodities)
        if cid is None:
            skip("commodity_not_identified")
            continue
        if cid not in intake:
            skip("no_intake_data_for_commodity")
            continue
        groups.setdefault((key, cid), []).append(v)

    out = []
    for (key, cid), vals in sorted(groups.items()):
        if len(vals) < min_measured:
            skip("too_few_measured_values")
            continue
        g = intake[cid]
        est = (estimate_cancer(key, names[cid], vals, g) if key in CANCER_HAZARDS
               else estimate_threshold(vals, g, *refs[key]))
        out.append({"hazard_key": key, "commodity_id": cid, "n_measured": len(vals), "intake_g_per_day": g,
                    "concentration_median_ug_per_kg": _quantile(vals, 0.5),
                    "concentration_p95_ug_per_kg": _quantile(vals, 0.95), **est})
    return out, skipped


COLUMNS = ["hazard_key", "commodity_id", "method", "n_measured", "concentration_median_ug_per_kg",
           "concentration_p95_ug_per_kg", "intake_g_per_day", "exposure_median_ng_per_kg_bw_day",
           "incidence_median_per_100k", "cases_per_year_median", "cases_per_year_p2_5", "cases_per_year_p97_5",
           "margin_of_exposure_median", "hazard_quotient_median", "hazard_quotient_p95",
           "reference_ug_per_kg_bw_day", "reference_label", "potency_source"]


def run(origin: str = "IN", min_measured: int = MIN_MEASURED) -> dict:
    from pipeline.config import pg_connect
    conn = pg_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("""SELECT h.hazard_key, n.product_name, h.result_value, h.result_unit
                           FROM rasff_hazards h JOIN rasff_notifications n USING (notif_id)
                           WHERE %s = ANY(n.origin_countries) AND h.result_qualifier = '=' AND h.result_value > 0
                             AND h.hazard_key IS NOT NULL AND h.result_unit IN ('mg/kg', 'ug/kg')""", (origin,))
            rows = cur.fetchall()
            cur.execute("SELECT id, name_canonical, COALESCE(aliases, '{}') FROM commodities")
            commodities = cur.fetchall()
            cur.execute("""SELECT commodity_id, grams_per_day FROM icmr_consumption
                           WHERE state IS NULL AND age_group = 'adult' AND sex = 'all'""")
            intake = {c: float(g) for c, g in cur.fetchall()}
            # lowest positive reference value per hazard = the most protective one
            cur.execute("""SELECT c.name_canonical, d.tdi_ug_per_kg_day, d.disease_name, d.source_reference
                           FROM dose_response_params d JOIN contaminants c ON c.id = d.contaminant_id
                           WHERE d.tdi_ug_per_kg_day > 0 ORDER BY d.tdi_ug_per_kg_day DESC""")
            refs = {k: (float(v), f"{dis}: {src or ''}".strip()) for k, v, dis, src in cur.fetchall()}
        estimates, skipped = build(rows, commodities, intake, refs, min_measured)
        with conn.cursor() as cur:
            cur.execute("DELETE FROM rasff_burden_estimates WHERE origin = %s", (origin,))
            for e in estimates:
                cur.execute(
                    f"""INSERT INTO rasff_burden_estimates (origin, basis, model_version, {', '.join(COLUMNS)})
                        VALUES (%s, %s, %s, {', '.join(['%s'] * len(COLUMNS))})""",
                    (origin, BASIS, MODEL_VERSION, *[e.get(c) for c in COLUMNS]))
        conn.commit()
    finally:
        conn.close()
    summary = {"measured_rows_read": len(rows), "estimates_written": len(estimates),
               **{f"skipped_{k}": v for k, v in sorted(skipped.items())}}
    if not estimates:
        summary["note"] = (f"no estimates: needs >= {min_measured} exact mg/kg or ug/kg results for one hazard in "
                           "one identifiable commodity, plus icmr_consumption for it")
    return summary


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--origin", default="IN")
    ap.add_argument("--min-measured", type=int, default=MIN_MEASURED)
    a = ap.parse_args()
    for k, v in run(a.origin, a.min_measured).items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
