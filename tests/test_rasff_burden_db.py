"""Round trip of models/rasff_burden.py through a real Postgres.

Skipped unless FOODSAFE_TEST_DATABASE_URL points at a throwaway database that
scripts/bootstrap_db.py has built. It inserts synthetic notifications, runs the
model and rolls the rows back out, so never point it at production.
"""

from __future__ import annotations

import os

import pytest

URL = os.environ.get("FOODSAFE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="needs FOODSAFE_TEST_DATABASE_URL (throwaway database)")

# Far outside real RASFF ids, and a made-up origin so real rows are never replaced.
FIRST_ID, ORIGIN = 990_000_000, "ZZ"
CASES = [("aflatoxin_b1", "groundnut kernels", 12.0, "ug/kg"),
         ("lead", "chilli powder", 0.2, "mg/kg"),
         ("cadmium", "basmati rice", 0.1, "mg/kg")]


def test_measured_rows_become_estimates(monkeypatch):
    import psycopg2

    monkeypatch.setenv("DATABASE_URL", URL)
    from models import rasff_burden
    from pipeline import config

    monkeypatch.setattr(config, "pg_connect", lambda *a, **k: psycopg2.connect(URL))
    conn = psycopg2.connect(URL)

    def clean():
        with conn, conn.cursor() as cur:
            cur.execute("DELETE FROM rasff_burden_estimates WHERE origin = %s", (ORIGIN,))
            cur.execute("DELETE FROM rasff_hazards WHERE notif_id >= %s", (FIRST_ID,))
            cur.execute("DELETE FROM rasff_notifications WHERE notif_id >= %s", (FIRST_ID,))

    clean()
    try:
        with conn, conn.cursor() as cur:
            n = FIRST_ID
            for hazard, product, value, unit in CASES:
                for i in range(6):
                    cur.execute("INSERT INTO rasff_notifications (notif_id, validation_date, origin_countries, "
                                "product_name, source_url) VALUES (%s, '2026-01-01', %s, %s, 'test://synthetic')",
                                (n, [ORIGIN], product))
                    cur.execute("INSERT INTO rasff_hazards (notif_id, hazard, result_value, result_qualifier, "
                                "result_unit, hazard_key) VALUES (%s, 'synthetic', %s, '=', %s, %s)",
                                (n, value * (1 + i / 10), unit, hazard))
                    n += 1
        summary = rasff_burden.run(origin=ORIGIN)
        assert summary["measured_rows_read"] == 18
        assert summary["estimates_written"] == 3
        with conn, conn.cursor() as cur:
            cur.execute("SELECT hazard_key, cases_per_year_median, hazard_quotient_median "
                        "FROM rasff_burden_estimates WHERE origin = %s", (ORIGIN,))
            got = {k: (cases, hq) for k, cases, hq in cur.fetchall()}
        assert got["aflatoxin_b1"][0] > 0 and got["aflatoxin_b1"][1] is None
        assert got["lead"][1] > 0 and got["cadmium"][1] > 0
    finally:
        clean()
        conn.close()
