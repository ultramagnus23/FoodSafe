-- ============================================================
-- FoodSafe India — Schema Additions (migration_027)
-- Run AFTER schema_migration_026.sql
--
-- 1. rasff_burden_estimates: output of models/rasff_burden.py, which feeds the
--    measured results in EU RASFF notifications (rasff_hazards.result_value) into
--    the JECFA-based engine in models/burden_engine.py. National scale: RASFF
--    carries no Indian district, so this table has none either.
--
--    These are SCENARIOS, not estimates of illness in India: RASFF lists
--    consignments the EU flagged (border rejections and market findings), a sample
--    biased towards high values. Each row says "if the Indian adult diet held this
--    commodity at the contamination EU authorities measured, then ...".
--
-- 2. Lead reference values in dose_response_params. JECFA withdrew the lead PTWI in
--    2010 and EFSA (2010) found no threshold, so no tolerable daily intake exists. The
--    two lead rows had none (0 / NULL), so the threshold branch of disease_burden never
--    produced a hazard quotient for lead. They now carry EFSA's BMDL reference points
--    (µg/kg bw/day) as the denominator: HQ > 1 means intake is above the dose at which
--    EFSA modelled a 1% effect; EFSA treats a margin of exposure < 10 (HQ > 0.1) as of
--    possible concern. Idempotent: only rows still NULL/0 are touched.
-- ============================================================

CREATE TABLE IF NOT EXISTS rasff_burden_estimates (
    id                              SERIAL PRIMARY KEY,
    origin                          TEXT NOT NULL,
    hazard_key                      TEXT NOT NULL,
    commodity_id                    INT  NOT NULL REFERENCES commodities (id),
    method                          TEXT NOT NULL CHECK (method IN ('jecfa_cancer_potency', 'reference_point_hq')),
    n_measured                      INT  NOT NULL,
    concentration_median_ug_per_kg  NUMERIC,
    concentration_p95_ug_per_kg     NUMERIC,
    intake_g_per_day                NUMERIC,
    exposure_median_ng_per_kg_bw_day NUMERIC,
    incidence_median_per_100k       NUMERIC,
    cases_per_year_median           NUMERIC,
    cases_per_year_p2_5             NUMERIC,
    cases_per_year_p97_5            NUMERIC,
    margin_of_exposure_median       NUMERIC,
    hazard_quotient_median          NUMERIC,
    hazard_quotient_p95             NUMERIC,
    reference_ug_per_kg_bw_day      NUMERIC,
    reference_label                 TEXT,
    potency_source                  TEXT,
    basis                           TEXT NOT NULL,
    model_version                   TEXT NOT NULL,
    computed_at                     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (origin, hazard_key, commodity_id, method)
);

GRANT SELECT ON rasff_burden_estimates TO foodsafe_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO foodsafe_app;

UPDATE dose_response_params d
SET tdi_ug_per_kg_day = 0.5,
    source_reference  = 'EFSA CONTAM Panel (2010) doi:10.2903/j.efsa.2010.1570: developmental neurotoxicity BMDL01 = 0.5 µg/kg bw/day '
                        '(reference point, not a TDI: JECFA withdrew the PTWI in 2010, no threshold exists)'
FROM contaminants c
WHERE c.id = d.contaminant_id AND c.name_canonical = 'lead'
  AND d.disease_icd10 = 'F80-F89' AND (d.tdi_ug_per_kg_day IS NULL OR d.tdi_ug_per_kg_day = 0);

UPDATE dose_response_params d
SET tdi_ug_per_kg_day = 1.5,
    source_reference  = 'EFSA CONTAM Panel (2010) doi:10.2903/j.efsa.2010.1570: systolic blood pressure BMDL01 = 1.5 µg/kg bw/day '
                        '(reference point, not a TDI: JECFA withdrew the PTWI in 2010, no threshold exists)'
FROM contaminants c
WHERE c.id = d.contaminant_id AND c.name_canonical = 'lead'
  AND d.disease_icd10 = 'I25' AND (d.tdi_ug_per_kg_day IS NULL OR d.tdi_ug_per_kg_day = 0);
