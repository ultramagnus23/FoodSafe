"""Regression: a combo whose records all have NULL/zero raw_value_ppb must be skipped,
not crash the whole daily disease-burden batch with IndexError in np.percentile()."""

from __future__ import annotations

import pytest

from models.disease_burden import DiseaseBurdenEstimator


def _estimator_with_records(records):
    est = object.__new__(DiseaseBurdenEstimator)  # no DB connection needed
    est._load_records = lambda district_id, commodity_id, contaminant_id: records
    return est


@pytest.mark.parametrize("bad", [None, 0, 0.0])
def test_all_unusable_values_returns_none_instead_of_raising(bad):
    records = [{"raw_value_ppb": bad, "state": "Kerala"} for _ in range(5)]
    est = _estimator_with_records(records)
    drp = {"model_type": "linear_no_threshold"}
    assert est.estimate(1, 1, 1, drp) is None


def test_below_min_records_still_returns_none():
    est = _estimator_with_records([{"raw_value_ppb": 4.0, "state": "Kerala"}])
    assert est.estimate(1, 1, 1, {"model_type": "threshold"}) is None
