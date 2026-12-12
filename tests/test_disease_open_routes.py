"""
The open burden routes in api/routes/disease.py: input -> result with no login and no database
(/v1/disease/estimate), and the stored RASFF scenarios (/v1/disease/rasff-burden) against a fake pool.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import disease as D


class _Conn:
    def __init__(self, rows):
        self.rows, self.log = rows, []

    async def fetch(self, sql, *args):
        self.log.append(args)
        return self.rows


class _Acquire:
    def __init__(self, c):
        self.c = c

    async def __aenter__(self):
        return self.c

    async def __aexit__(self, *exc):
        return False


class _Pool:
    def __init__(self, c):
        self.c = c

    def acquire(self):
        return _Acquire(self.c)


def make(monkeypatch, rows=()):
    conn = _Conn(list(rows))
    monkeypatch.setattr(D, "get_pool", lambda: _Pool(conn))
    app = FastAPI()
    app.include_router(D.disease_router, prefix="/v1/disease")
    c = TestClient(app)
    c.conn = conn
    return c


def test_estimate_matches_the_engine_formula(monkeypatch):
    c = make(monkeypatch)
    r = c.get("/v1/disease/estimate", params={"concentration_ug_per_kg": 10, "intake_g_per_day": 100,
                                              "body_weight_kg": 60, "hbsag_prevalence": 0.03,
                                              "population": 1_000_000, "draws": 400})
    assert r.status_code == 200
    j = r.json()
    assert j["exposure_median_ng_per_kg_bw_day"] == pytest.approx(10 * 100 / 60)
    assert j["cases_p2_5"] <= j["cases_median"] <= j["cases_p97_5"]
    assert j["moe_concern"] is True
    assert "not a count of illness" in j["caveat"]


def test_estimate_of_a_clean_food_is_zero_cases(monkeypatch):
    c = make(monkeypatch)
    j = c.get("/v1/disease/estimate", params={"concentration_ug_per_kg": 0, "intake_g_per_day": 100}).json()
    assert j["cases_median"] == 0 and j["margin_of_exposure_median"] is None and j["moe_concern"] is False


@pytest.mark.parametrize("params", [
    {"concentration_ug_per_kg": -1, "intake_g_per_day": 100},
    {"concentration_ug_per_kg": 5},
    {"concentration_ug_per_kg": 5, "intake_g_per_day": 100, "hbsag_prevalence": 1.5},
    {"concentration_ug_per_kg": 5, "intake_g_per_day": 100, "draws": 10},
])
def test_estimate_rejects_bad_input(monkeypatch, params):
    assert make(monkeypatch).get("/v1/disease/estimate", params=params).status_code == 422


def test_rasff_burden_empty_says_why(monkeypatch):
    c = make(monkeypatch)
    j = c.get("/v1/disease/rasff-burden").json()
    assert j["estimates"] == [] and "at least 5" in j["caveat"]
    assert c.conn.log == [("IN",)]


def test_rasff_burden_rejects_bad_origin(monkeypatch):
    assert make(monkeypatch).get("/v1/disease/rasff-burden?origin=india").status_code == 422
