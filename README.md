# FoodSafe India

An open, evidence-first food-safety platform for India, built on public records
only. It compares India's legal limits with the EU, Codex and the US; links the
contamination found in food to the diseases its hazards cause (with sources);
gives country, state and packaged-food nutrition context; and is honest about how
little Indian testing data is public (see [`docs/PAPER_SCOPING.md`](docs/PAPER_SCOPING.md)).

**Live platform:** [foodsafev2.vercel.app](https://foodsafev2.vercel.app) (Next.js app in
`frontend/`, deployed from `main`; data refreshed daily). **API:**
[foodsafe-fll9.onrender.com](https://foodsafe-fll9.onrender.com/docs) (`/v1/...`; free tier,
so the first request after idle takes about a minute). **Data snapshot / static portal:**
[ultramagnus23.github.io/FoodSafe](https://ultramagnus23.github.io/FoodSafe/).

**Research plan** (the paper: estimating the disease burden of food contamination in India
from open data): [`docs/RESEARCH_PLAN.md`](docs/RESEARCH_PLAN.md), summarised for supervisors at
[foodsafev2.vercel.app/brief](https://foodsafev2.vercel.app/brief). **Platform structure,
models, findings and limits:** [`docs/PLATFORM.md`](docs/PLATFORM.md).

## Run it locally

Needs Python 3.12+, Node 20+ and PostgreSQL binaries on the machine (`scoop install postgresql`
on Windows). The cloud database is not required: `scripts/local_db.py` keeps a private cluster in
`.localdb/` (git-ignored, port 5440, it never touches another Postgres on the machine).

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install pytest rapidfuzz psycopg2-binary numpy scipy networkx boto3 pytesseract click Pillow pdf2image beautifulsoup4 lxml dateparser python-dotenv pdfplumber pydantic fastapi httpx asyncpg PyJWT bcrypt email-validator uvicorn scikit-learn certifi spacy
.venv\Scripts\python.exe -m pytest tests/ -q                          # 600+ tests, no database needed
.venv\Scripts\python.exe -m scripts.local_db up                       # create, start and migrate the local database
$env:DATABASE_URL = (.venv\Scripts\python.exe -m scripts.local_db url) # wins over the DATABASE_URL in .env
$env:JWT_SECRET = "local-dev-secret"
.venv\Scripts\python.exe -m scripts.run_ingest_local --skip-browser   # the daily ingest, step by step, with a results table
.venv\Scripts\python.exe -m uvicorn api.main:app --port 8000          # API at /docs
cd frontend; npm install; npm run dev                                   # app at localhost:3000
```

`scripts.run_ingest_local` is `.github/workflows/ingest.yml` as one command (quick limits by default,
`--full` for the scheduled ones). Sources that need a headless browser are skipped with
`--skip-browser`; AGMARKNET only answers from an Indian connection and has its own workflow.
`python -m scripts.local_db status | down | reset` shows state, stops it, or deletes the data.
If the cloud database rejects your password, see [`docs/SUPABASE_RECOVERY.md`](docs/SUPABASE_RECOVERY.md).

Input to result without a database: `GET /v1/disease/estimate?concentration_ug_per_kg=10&intake_g_per_day=100`
returns exposure, expected liver-cancer cases a year with a 95% interval, and the margin of exposure.
With the ingest done, `GET /v1/disease/rasff-burden` returns the stored scenarios and
`GET /v1/meta/state-forecast` returns next year's expected non-conforming share per state.

## What works today (2026-12-13)

- Compares India's legal limits with the EU, Codex and the US, links contamination records to the
  diseases their hazards cause, and gives packaged-food and country context (sections below).
- **Prediction engine, two layers** ([`docs/PREDICTION_ENGINE.md`](docs/PREDICTION_ENGINE.md)):
  - Dose-response: `models/burden_engine.py` (JECFA aflatoxin potency, Monte Carlo, margin of exposure;
    reproduces Liu and Wu 2010), `models/rasff_burden.py` (scenarios from measured RASFF values) and
    `models/burden_state.py` (state layer, plausibility bound, consistency check, sensitivity ranking).
  - Occurrence: `models/state_forecast.py` forecasts each state's non-conforming share for the next
    fiscal year with an 80% interval, fitted to the real Lok Sabha sampling figures and scored on earlier
    years (see the doc for the measured coverage).
- Runs end to end on a local database: schema, every public ingest, derived tables, API.
- The daily cloud ingest has succeeded every day from 2026-12-07 to 2026-12-11 (`gh run list`).
- RASFF ingest reads the API's current `findings` field (it used to be `hazards`; the change had
  silently stopped hazard ingestion).

## What comes next

1. Load state inputs: HCES intake by state, state hepatitis B carrier share, observed liver-cancer
   cases by state (ICMR-NCRP or GBD). Without the last one the plausibility bound cannot run.
2. The occurrence review (aflatoxin concentrations by food) that replaces RASFF as the contamination input.
3. Limit scenarios (cap concentrations at India's, the EU's, Codex's limit) and variance-based sensitivity.
4. DALYs from cases; surface the burden results in the Next.js app.
5. A learned layer, only once contamination and illness are recorded for the same places.

## What was added on 2026-10-06

| Area | What | Where |
|---|---|---|
| One platform | The Next.js app is now the single public site on Vercel, with every dataset: disease engine, standards, findings, hazards, places, nutrition, sources, research, directory, briefing. Builds as a static export from the repository root (the Vercel deploys had failed since 2026-09-11) | `vercel.json`, `frontend/`, `docs/DEPLOYMENT.md` §5 |
| Disease engine | Burden step: expected cases from dietary exposure with JECFA cancer potency, Monte Carlo uncertainty, margin of exposure; reproduces Liu & Wu (2010) for India | `models/burden_engine.py`, `tests/test_burden_engine.py` |
| API | Visitors are told apart behind Render's proxy (CF-Connecting-IP); anonymous reads of the open data routes allow 2,000 requests a day instead of 20 | `api/main.py`, `api/public_rate_limit.py` |
| Paper | Scope, questions, data, methods, validation, timeline | `docs/RESEARCH_PLAN.md` |

## What was added on 2026-10-03

| Area | What | Docs |
|---|---|---|
| Standards | ~56,000 legal limits from FSSAI (CTR compendium v IX), the EU (pesticide MRLs + Reg. 2023/915), Codex (CXLs + CXS 193) and the US (40 CFR 180); India-vs-world comparison of ~1,700 food–hazard pairs | [`docs/STANDARDS.md`](docs/STANDARDS.md) |
| Hazard → health | IARC groups for 1,128 agents; 52 curated hazards with cited outcomes; ADI/ARfD/TDI values | [`docs/HAZARD_KB.md`](docs/HAZARD_KB.md) |
| ML | hazard-category text classifier trained on 15,210 EU notifications, tested on 6,934 later ones: accuracy 0.918, macro-F1 0.777 | [`docs/MODEL_HAZARD_CLASSIFIER.md`](docs/MODEL_HAZARD_CLASSIFIER.md) |
| Health | disease classification of every RASFF finding; health-outcome profiles per origin country; safe-intake calculator | `models/health_*.py`, `models/safe_intake.py` |
| Places | RASFF for every origin country; WHO food-safety capacity + global foodborne burden; World Bank nutrition indicators; Indian state profiles | `country_indicators.py`, `api/routes/places.py` |
| Nutrition | ~21,000 packaged foods sold in India (Open Food Facts) with UK front-of-pack traffic lights | `off_india.py`, `models/nutrition.py` |
| API | `/v1/standards`, `/v1/hazards`, `/v1/classify`, `/v1/health`, `/v1/countries`, `/v1/global`, `/v1/nutrition`, `/v1/places`; `/v1/rasff` takes `origin` | `api/routes/` |

## Current state (checked 2026-09-19; additions above dated 2026-10-03)

Each line says how it was verified. Where something is only reported, it says so.

- **Daily ingest** (`.github/workflows/ingest.yml`, GitHub Actions): scheduled
  runs succeeded every day 2026-09-12 → 2026-09-17. The 2026-09-18 scheduled run
  **failed** at the schema-sync step (a migration re-ran against rows written by
  a newer source; fixed the same day, `schema_migration_009/017`, and the sync
  step has passed against the production database since). Before that, every
  scheduled run since the workflow was created (2026-07-04) failed because the
  original Supabase project had been deleted, 6 successes and 71 failures in
  total (`gh run list`).
- **Database:** Supabase, recreated 2026-09-11 and **real-only**, no synthetic
  rows (`seed_demo.sql` / `pipeline/seed_enforcement.py` are not loaded in
  production).
- **Tests:** 536 passing on 2026-10-03 (`pytest tests/`).
- **Standards, knowledge base, countries, packaged foods in production:** the
  2026-10-03 run of `standards.yml` (run 37091692036, job logs) loaded 56,619
  legal limits (FSSAI 1,573; EU 35,351 MRLs + 403 contaminant levels; Codex
  6,490 + 134; US 12,668), 789 hazard→outcome links, 39,172 country indicator
  values, 10,494 WHO burden rows and 21,188 packaged foods, and recomputed 1,711
  India-vs-world comparisons (India above the EU in 831), the same counts as the
  local verification. Whole run: 9 minutes.
- **EU RASFF, every origin, in production:** backfilled 2026-10-03 (runs
  37105982825 and 37109255918, job logs): 32,786 notifications from 164 origins,
  35,208 classified hazards, health-outcome profiles for 97 origin countries;
  India 2,228 notifications (third after Türkiye and Poland). 28 details failed
  with transient HTTP 500s and are retried by the daily run.
- **API and Next.js frontend (checked 2026-10-06):** the API runs at
  `foodsafe-fll9.onrender.com` (OpenAPI title "FoodSafe India API" v1.1.0, every `/v1/...`
  route of this repo, deployed from `main`). The frontend is
  [foodsafev2.vercel.app](https://foodsafev2.vercel.app). `foodsafe-api.onrender.com` and
  `food-safe.vercel.app` are *different* applications, not this project.
- **Public portal** (GitHub Pages,
  [ultramagnus23.github.io/FoodSafe](https://ultramagnus23.github.io/FoodSafe/)):
  since 2026-10-03 a live portal rebuilt daily from production by
  `.github/workflows/deploy-pages.yml`; checked in a browser on 2026-10-03 after
  the production loads (standards, hazards, safe intake, countries, burden,
  states, nutrition, sources render; no console errors). The July 2026 execution
  record moved to [`record.html`](https://ultramagnus23.github.io/FoodSafe/record.html).

### What real data is in the database

| Source | What it is | Status |
|---|---|---|
| openFDA food enforcement | US recalls (comparison baseline, ~119 rows on 2026-09-16, not re-counted) | real, converged |
| Lok Sabha: state enforcement | State/UT × year samples analysed, cases, convictions, licences cancelled (350 rows, job log 2026-09-18) | real |
| **Lok Sabha: state sampling outcomes** | State/UT × year samples analysed **vs found non-conforming**, 2013-14 → 2025-26 (539 rows from 16 strictly-validated tables, job log 2026-09-18), [`docs/LOKSABHA_SAMPLING.md`](docs/LOKSABHA_SAMPLING.md) | real; the only source with a pass side |
| **Lok Sabha: pesticide residues (MPRNL)** | National commodity × period counts of samples analysed **vs above the FSSAI residue limit**, 2012-13 → 2018-19 (73 rows from 6 answers; production run 2026-09-19 inserted the same 73 as the local check, job log), [`docs/LOKSABHA_PESTICIDE.md`](docs/LOKSABHA_PESTICIDE.md) | real contamination test results with a pass side, national grain only; 8 of 16 multiply-reported cells disagree between an early and later vintage |
| FSSAI Annual Report | national enforcement metrics, 3 fiscal years | real |
| FSSAI labs / commissioners | testing-lab (255) and state-commissioner directories | real directories |
| AGMARKNET | district/commodity reference geography | real but flaky: the API returned HTTP 400 in every run I checked (2026-09-16 → 09-18) |
| Local news (5 metros) | locality-tagged food-safety events | real but thin (~1 usable record per run) |
| OpenAlex + Europe PMC | ~1,860 peer-reviewed papers linking 9 contaminants to health outcomes (derived from run logs; `GET /v1/research/summary` gives the live count) | a citation layer, feeds no score |
| FoSCoS recalls | the regulator's recall portal | **gated**: see below |

**There is no district-level India risk data**, so the district risk map is
empty on purpose rather than filled with invented numbers.

### The access gate

`foscos.fssai.gov.in` refuses anonymous API access (401). The weekly CI probe
has failed every week since 2026-08-10; on 2026-09-18 the GitHub runner could
not connect at all (`ERR_CONNECTION_TIMED_OUT`, one reading), while a local check
the same day loaded the page but saw it render empty after its CSRF bootstrap
returned 401. So the page behaves differently by network, the cause of the CI
non-connection is **not established**, and the portal also varies with its daily
maintenance window. See the dated evidence and its limits in
[`docs/PAPER_SCOPING.md`](docs/PAPER_SCOPING.md) §5b and
[`docs/FSSAI_INGESTION.md`](docs/FSSAI_INGESTION.md). The RTI filed 2026-07-11
(FSSAI/R/E/26/00836) was answered as unable to provide the data directly.

## What the models do, and don't

- **Risk scores** (`models/aggregate.py`): a statistical aggregation (fail rate,
  Wilson interval) over enforcement records. With no real district-level
  records there is nothing to score, so none are shown.
- **Backtest on state sampling outcomes**
  ([`docs/BACKTEST_SAMPLING.md`](docs/BACKTEST_SAMPLING.md)): a state's
  non-conforming rate one year predicts the next far better than the national
  rate (average error 4.8 vs 13.1 percentage points), but **no model beat simply
  reusing last year's rate**, and the persistence may reflect where inspectors
  sample rather than food risk. It measures a testing rate, not food safety.
- **Disease-burden estimates**: a dose-response calculation
  (`models/disease_burden.py`), not a trained model; it produces nothing on the
  real-only database because there are no district-level measurements to feed it.
- The openFDA backtest is a published null result
  ([`docs/BACKTEST_REPORT.md`](docs/BACKTEST_REPORT.md)): every record is a
  recall, so there is no pass class.

## Orchestration

`pipeline/airflow_dags.py` contains Airflow DAG definitions, but no Airflow
instance has ever been deployed and those DAGs have never run. What actually
runs is `pipeline/run_and_log.py`
(`python -m pipeline.run_and_log <source> --limit N`), called from the GitHub
Actions cron. That is sufficient at this scale and Airflow is not recommended
here; the file is left in place for whoever wants to decide otherwise.
Failed steps (including `continue-on-error` ones whose green check hides a
failure) are meant to be reported to one rolling GitHub issue by
`scripts/ingest_alert.py`. The old alert steps never worked (their label didn't
exist); the replacement is unit-tested with a fake `gh` and **fired for real on
2026-09-19** (issue #8: the FoSCoS scraper could not classify a failed page load,
which turned out to be the runner's usual non-connection, see
`docs/PAPER_SCOPING.md` §5b; issue #8 can be closed once the next run is clean).

## Not done / open

- Rotate the Supabase database password and `JWT_SECRET` (both were pasted in
  chat). Confirm the real API and frontend URLs.
- Legal review of the disclaimer copy (`docs/PRE_LAUNCH_OPS.md`).
- Activate row-level security (scaffolding exists, deliberately not switched on:
  `docs/RLS_ACTIVATION.md`).
- Add the RTI reply letter to `docs/`; finish the Semantic Scholar leg of the
  novelty check (it was rate-limited).
- Not built: national year-by-year sampling tables (traps recorded in
  `docs/LOKSABHA_SAMPLING.md`), State Food Safety Index scores
  (`docs/REACHABLE_TEXT_INVENTORY.md`), any district-level real data.

For the technical inventory see [`LAUNCH_CHECKLIST.md`](LAUNCH_CHECKLIST.md) and
[`docs/`](docs/).
