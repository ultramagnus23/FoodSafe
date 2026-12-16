"""
models/disease_burden.py without a database: the estimator's DB reads are
replaced by in-memory rows.

Regression: from 2026-10-06 every scheduled `compute_all` died with
"IndexError: index -1 is out of bounds for axis 0 with size 0". local_news
had added district-tagged rows with raw_value_ppb = 0.0 (a news report has no
measurement); estimate() counted those rows toward MIN_RECORDS but dropped
them from the value array, so np.percentile got an empty array.
"""

from __future__ import annotations

from models.dietary_exposure import ExposureEstimate
from models.disease_burden import MIN_RECORDS, DiseaseBurdenEstimator

THRESHOLD_DRP = {
    "contaminant_id": 1, "disease_icd10": "N28.9", "model_type": "threshold",
    "tdi_ug_per_kg_day": 0.0171, "slope_factor": None, "background_incidence_per_100k": None,
}
LINEAR_DRP = {
    "contaminant_id": 2, "disease_icd10": "C22.0", "model_type": "linear_no_threshold",
    "tdi_ug_per_kg_day": None, "slope_factor": 0.0000072, "background_incidence_per_100k": 2.5,
}


class _FakeExposure:
    def __init__(self, grams_per_day=100.0):
        self.grams = grams_per_day
        self._conn = None

    def estimate(self, contamination_ppb, commodity_id, state=None, consumer_type="mean", population="adult"):
        if self.grams is None:
            return ExposureEstimate(None, None, None, None, contamination_ppb, consumer_type, "no_consumption_data")
        intake = contamination_ppb * (self.grams / 1000.0) / 60.0
        return ExposureEstimate(intake, intake * 7, None, self.grams, contamination_ppb, consumer_type, "test")


def _estimator(rows, grams_per_day=100.0):
    est = DiseaseBurdenEstimator(conn=object())
    est.exposure = _FakeExposure(grams_per_day)
    est._load_records = lambda *_a, **_k: rows  # noqa: SLF001
    return est


def _rows(*values):
    return [{"raw_value_ppb": v, "state": "Maharashtra"} for v in values]


def test_unmeasured_rows_are_skipped_not_a_crash():
    est = _estimator(_rows(0.0, 0.0, 0.0, None))
    assert est.estimate(1, 1, 1, THRESHOLD_DRP) is None
    assert est.last_skip_reason == "too_few_measured_values"


def test_unmeasured_rows_do_not_count_toward_minimum():
    measured = [5.0] * (MIN_RECORDS - 1)
    est = _estimator(_rows(*measured, 0.0, 0.0, 0.0))
    assert est.estimate(1, 1, 1, THRESHOLD_DRP) is None


def test_measured_rows_give_hazard_quotient():
    est = _estimator(_rows(10.0, 20.0, 30.0, 0.0))
    r = est.estimate(1, 1, 1, THRESHOLD_DRP)
    assert r is not None
    assert r.n_enforcement_records == 3          # the 0.0 row is not counted
    assert r.mean_exposure_ppb == 20.0
    expected_intake = 20.0 * 0.1 / 60.0
    assert abs(r.hazard_quotient - round(expected_intake / 0.0171, 3)) < 1e-9
    assert 0.0 <= r.twi_exceedance_fraction <= 1.0


def test_measured_rows_give_paf_with_ci():
    est = _estimator(_rows(2.0, 4.0, 8.0))
    r = est.estimate(1, 1, 2, LINEAR_DRP)
    assert r is not None
    assert r.paf_lower_ci <= r.population_attributable_fraction <= r.paf_upper_ci


def test_no_consumption_data_is_reported():
    est = _estimator(_rows(10.0, 20.0, 30.0), grams_per_day=None)
    assert est.estimate(1, 1, 1, THRESHOLD_DRP) is None
    assert est.last_skip_reason == "no_consumption_data"
