---
name: foodsafe-guide
description: Set up, run and test FoodSafe India (open food-safety platform on public records, disease-burden engine, Next.js app and FastAPI). Use before changing code, data pipelines or the app in this repo.
---

# FoodSafe India: working guide

## What it is

An evidence-first food-safety platform for India, built on public records only. It compares India's legal limits with the EU, Codex and the US, links contamination records to the diseases their hazards cause, and estimates disease burden (dose-response engine and a state-level occurrence forecast).

- App: Next.js in `frontend/`, live at foodsafev2.vercel.app, deployed from `main`.
- API: FastAPI (`api/`), on Render free tier (first request after idle takes about a minute).
- Pipelines: `pipeline/` ingests (openFDA, RASFF, AGMARKNET and others) run by GitHub Actions.
- Models: `models/` (burden engine, RASFF burden, state forecast).

## State

Daily cloud ingest running. On 16 Dec 2026, PR 9 and PR 10 (burden engine fixes) were open. Next steps in the README: state inputs (intake, hepatitis B share, observed liver cancer), an aflatoxin occurrence review, limit scenarios, DALYs.

## Setup

Python 3.12+, Node 20+ and PostgreSQL binaries. The cloud database is not needed: `scripts/local_db.py` runs a private cluster in `.localdb/` on port 5440.

```bash
python -m venv .venv && . .venv/bin/activate
pip install pytest rapidfuzz psycopg2-binary numpy scipy networkx boto3 pytesseract click Pillow pdf2image beautifulsoup4 lxml dateparser python-dotenv pdfplumber pydantic fastapi httpx asyncpg PyJWT bcrypt email-validator uvicorn scikit-learn certifi spacy
```

## Tests (what CI runs)

```bash
python -m pytest tests/ -q          # 600+ tests, no database needed
```

## Run locally

```bash
python -m scripts.local_db up
export DATABASE_URL=$(python -m scripts.local_db url)
export JWT_SECRET=local-dev-secret
python -m scripts.run_ingest_local --skip-browser
python -m uvicorn api.main:app --port 8000          # API docs at /docs
cd frontend && npm install && npm run dev           # app at localhost:3000
```

## Rules for this repo

- Public records only. Every figure carries its source.
- Be honest about missing Indian testing data; `docs/PAPER_SCOPING.md` explains why.
- Schema changes are new `schema_migration_NNN.sql` files at the repo root; never edit an applied one.
- If the cloud database rejects a password, read `docs/SUPABASE_RECOVERY.md` before changing anything.

## Where to look

`docs/PLATFORM.md`, `docs/PREDICTION_ENGINE.md`, `docs/RESEARCH_PLAN.md`, `LAUNCH_CHECKLIST.md`.

## Related repos

The index of all of Chaitanya's repos, with what each does and how they connect, is at https://github.com/ultramagnus23/ultramagnus23/blob/main/.claude/skills/ultramagnus23-repos/SKILL.md.

Last checked: 16 Dec 2026. If a command here fails, trust the README and CI over this file, then fix this file in the same PR.
