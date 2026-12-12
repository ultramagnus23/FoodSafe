"""
FoodSafe India: run the scheduled ingest against whatever DATABASE_URL points at.

This is .github/workflows/ingest.yml as a single command, so the whole chain
(schema sync, every source, the derived tables) can be exercised against a local
database when the cloud one is unavailable. Same modules, same order, same
`pipeline.run_and_log` wrapper, so each step also writes its pipeline_runs row.

    python -m scripts.local_db up
    $env:DATABASE_URL = (python -m scripts.local_db url)
    python -m scripts.run_ingest_local              # quick profile (default)
    python -m scripts.run_ingest_local --full       # the scheduled limits
    python -m scripts.run_ingest_local --only openfda rasff

Every step runs in its own subprocess with a timeout, a failure never stops the
next step (as continue-on-error does in CI), and the last lines are a table of
what each step did. Exit code is 1 only if a step the workflow does NOT mark
continue-on-error failed (schema sync, openFDA, aggregation).

Network: all sources are public web endpoints. A source that is unreachable from
this machine is reported as such, never filled in.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# (id, module args, scheduled-profile limit or None, quick-profile limit, hard=fail the run on error, needs_browser)
STEPS = [
    ("schema",              ["-m", "scripts.bootstrap_db"],                                None, None, True,  False),
    ("openfda",             ["-m", "pipeline.run_and_log", "openfda"],                       50,   10,   True,  False),
    ("rasff",               ["-m", "pipeline.run_and_log", "rasff"],                        400,   60,   False, False),
    ("rasff_global",        ["-m", "pipeline.run_and_log", "rasff_global"],                1500,   60,   False, False),
    ("loksabha_qa",         ["-m", "pipeline.run_and_log", "loksabha_qa"],                 None, None,  False, False),
    ("loksabha_sampling",   ["-m", "pipeline.run_and_log", "loksabha_sampling"],           None, None,  False, False),
    ("loksabha_pesticide",  ["-m", "pipeline.run_and_log", "loksabha_pesticide"],          None, None,  False, False),
    ("fssai_annual_report", ["-m", "pipeline.run_and_log", "fssai_annual_report"],         None, None,  False, False),
    ("fssai_recall",        ["-m", "pipeline.run_and_log", "fssai_recall"],                 100,  20,   False, True),
    ("fssai_commissioners", ["-m", "pipeline.run_and_log", "fssai_commissioners"],         None, None,  False, True),
    ("fssai_labs",          ["-m", "pipeline.run_and_log", "fssai_labs"],                  None, None,  False, True),
    ("local_news",          ["-m", "pipeline.run_and_log", "local_news"],                   50,   20,   False, False),
    ("research_evidence",   ["-m", "pipeline.run_and_log", "research_evidence"],           150,   15,   False, False),
    ("europepmc_evidence",  ["-m", "pipeline.run_and_log", "europepmc_evidence"],          150,   15,   False, False),
    ("health_profile",      ["-m", "models.health_profile"],                              None, None,  False, False),
    ("aggregation",         ["-m", "models.aggregate"],                                   None, None,  True,  False),
    ("disease_burden",      ["-m", "models.disease_burden", "compute_all"],               None, None,  False, False),
    ("rasff_burden",        ["-m", "models.rasff_burden"],                                None, None,  False, False),
    ("notifications",       ["-m", "models.notifications"],                               None, None,  False, False),
]
# agmarknet is deliberately absent: data.gov.in refuses non-Indian cloud runners and has its own
# workflow (.github/workflows/agmarknet-india.yml). Run `python -m pipeline.run_and_log agmarknet`
# from an Indian connection if you want it locally.


# first-ever listing of every RASFF origin reads ~330 pages; later runs stop after two known pages
SLOW_STEPS = {"rasff_global": 3600, "fssai_annual_report": 1200}


def run_step(step, full: bool, timeout: int) -> tuple[str, float, str]:
    sid, args, sched_limit, quick_limit, _hard, _browser = step
    cmd = [sys.executable, *args]
    limit = sched_limit if full else quick_limit
    if limit is not None:
        cmd += ["--limit", str(limit)]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    except subprocess.TimeoutExpired:
        return "TIMEOUT", time.time() - t0, f"no result after {timeout}s"
    out = (r.stdout or "") + (r.stderr or "")
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    summary = ""
    for ln in lines:
        if any(k in ln for k in ("inserted:", "fetched:", "scraped:", "rows_inserted", "estimates", "districts", "written")):
            summary = ln
            break
    if r.returncode != 0:
        tail = lines[-1] if lines else ""
        return "FAILED", time.time() - t0, tail[:160]
    return "ok", time.time() - t0, summary[:160]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--full", action="store_true", help="use the scheduled workflow's limits (slow)")
    ap.add_argument("--only", nargs="*", help="run just these step ids")
    ap.add_argument("--skip-browser", action="store_true",
                    help="skip steps that need a headless browser (playwright + chromium)")
    ap.add_argument("--timeout", type=int, default=900, help="seconds allowed per step")
    args = ap.parse_args()

    if not os.environ.get("DATABASE_URL"):
        sys.exit("DATABASE_URL is not set. For the local database: "
                 "python -m scripts.local_db up, then export the URL from `python -m scripts.local_db url`.")

    ids = {s[0] for s in STEPS}
    if args.only:
        unknown = set(args.only) - ids
        if unknown:
            sys.exit(f"unknown step(s): {', '.join(sorted(unknown))}. Known: {', '.join(sorted(ids))}")

    results = []
    hard_failed = False
    for step in STEPS:
        sid, *_rest = step
        hard, browser = step[4], step[5]
        if args.only and sid not in args.only:
            continue
        if browser and args.skip_browser:
            results.append((sid, "skipped", 0.0, "needs a headless browser (--skip-browser)"))
            continue
        print(f"-> {sid} ...", flush=True)
        status, secs, note = run_step(step, args.full, max(args.timeout, SLOW_STEPS.get(sid, 0)))
        results.append((sid, status, secs, note))
        print(f"   {status} in {secs:.0f}s {note}", flush=True)
        if status in ("FAILED", "TIMEOUT") and hard:
            hard_failed = True

    print("\n" + "step".ljust(22) + "result".ljust(10) + "secs".rjust(6) + "  note")
    for sid, status, secs, note in results:
        print(sid.ljust(22) + status.ljust(10) + f"{secs:6.0f}  " + note)
    return 1 if hard_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
