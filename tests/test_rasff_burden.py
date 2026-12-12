"""models/rasff_burden.py: which RASFF rows reach the engine, and what comes out."""

from __future__ import annotations

import pytest

from models import burden_engine as B
from models import rasff_burden as R

COMMODITIES = [(1, "groundnut", ["peanut"]), (2, "rice", ["basmati"]), (3, "chilli", ["chili"])]
INTAKE = {1: 15.0, 2: 250.0, 3: 8.0}


def test_unit_conversion_only_for_mass_fractions():
    assert R.to_ug_per_kg(0.005, "mg/kg") == pytest.approx(5.0)
    assert R.to_ug_per_kg(7, "ug/kg") == 7
    assert R.to_ug_per_kg(7, "mg/l") is None
    assert R.to_ug_per_kg(7, None) is None


def test_commodity_match_is_whole_word_and_unambiguous():
    assert R.match_commodity("Peanut kernels from India", COMMODITIES) == 1
    assert R.match_commodity("Basmati rice", COMMODITIES) == 2
    assert R.match_commodity("Rice and peanut snack", COMMODITIES) is None      # two commodities
    assert R.match_commodity("Licensed rice-free mix", COMMODITIES) == 2         # hyphen is a boundary
    assert R.match_commodity("Chilliwack sauce", COMMODITIES) is None            # not a whole word
    assert R.match_commodity(None, COMMODITIES) is None


def test_threshold_hq_arithmetic():
    e = R.estimate_threshold([100.0] * 3, grams_per_day=60, ref_ug_per_kg_bw_day=1.5, ref_label="x")
    # 100 µg/kg x 60 g / 1000 / 60 kg = 0.1 µg/kg bw/day -> HQ 0.1/1.5
    assert e["hazard_quotient_median"] == pytest.approx(0.1 / 1.5)
    assert e["hazard_quotient_p95"] == pytest.approx(0.1 / 1.5)


def test_cancer_estimate_matches_engine_for_constant_concentration():
    e = R.estimate_cancer("aflatoxin_b1", "groundnut", [10.0] * 6, grams_per_day=15, draws=300)
    ng = 10 * 15 / 60
    assert e["exposure_median_ng_per_kg_bw_day"] == pytest.approx(ng)
    assert e["margin_of_exposure_median"] == pytest.approx(B.AFLATOXIN_BMDL10_NG / ng)
    assert e["cases_per_year_p2_5"] <= e["cases_per_year_median"] <= e["cases_per_year_p97_5"]


def test_build_filters_and_groups():
    rows = [("aflatoxin_b1", "Peanuts", 0.02, "mg/kg")] * 4 + [("aflatoxin_b1", "Peanut butter", 30, "ug/kg")] + [
        ("lead", "Basmati rice", 0.5, "mg/kg")] * 5 + [
        ("aflatoxin_b1", "Peanut and rice mix", 9, "ug/kg"),       # two commodities
        ("aflatoxin_b1", "Peanuts", 9, "mg/l"),                  # not a mass fraction
        ("salmonella", "Peanuts", 1, "mg/kg")]                   # no engine for it
    out, skipped = R.build(rows, COMMODITIES, INTAKE, {"lead": (1.5, "SBP")}, min_measured=5)
    assert {(o["hazard_key"], o["commodity_id"]) for o in out} == {("aflatoxin_b1", 1), ("lead", 2)}
    lead = next(o for o in out if o["hazard_key"] == "lead")
    assert lead["n_measured"] == 5 and lead["method"] == "reference_point_hq"
    assert skipped == {"commodity_not_identified": 1, "not_a_positive_mass_fraction": 1}


def test_too_few_measured_values_are_reported_not_estimated():
    out, skipped = R.build([("lead", "Basmati rice", 0.5, "mg/kg")] * 2, COMMODITIES, INTAKE, {"lead": (1.5, "x")})
    assert out == [] and skipped == {"too_few_measured_values": 1}


def test_lead_migration_fills_both_rows_idempotently():
    sql = open("schema_migration_027.sql").read()
    assert sql.count("tdi_ug_per_kg_day IS NULL OR d.tdi_ug_per_kg_day = 0") == 2
    assert "SET tdi_ug_per_kg_day = 0.5" in sql and "SET tdi_ug_per_kg_day = 1.5" in sql
