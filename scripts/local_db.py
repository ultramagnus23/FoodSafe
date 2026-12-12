"""
FoodSafe India: project-local PostgreSQL for development.

The Supabase project is unreachable, so this gives the API, the ingest and the
tests a database that always works: a throwaway-able cluster living in
`.localdb/` inside the repo (git-ignored), on its own port, with trust auth on
127.0.0.1 only. It never touches any other Postgres on the machine.

    python -m scripts.local_db up        # init (first time), start, create db, apply schema
    python -m scripts.local_db status    # running? which tables? row counts
    python -m scripts.local_db url       # print the DATABASE_URL to export
    python -m scripts.local_db down      # stop the server (data stays)
    python -m scripts.local_db reset     # stop and DELETE the data directory

Then point the app at it for one shell session:

    PowerShell:  $env:DATABASE_URL = (python -m scripts.local_db url)
    bash:        export DATABASE_URL=$(python -m scripts.local_db url)

DATABASE_URL set in the environment wins over a `.env` file (python-dotenv does
not override), so the dead Supabase URL in `.env` does not need editing.

PostgreSQL binaries are found on PATH, then in a scoop install, then in the
usual Windows and Linux locations. Set PG_BIN to a bin directory to force one.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_DIR = REPO_ROOT / ".localdb"
DATA_DIR = LOCAL_DIR / "data"
LOG_FILE = LOCAL_DIR / "postgres.log"
PORT = int(os.environ.get("FOODSAFE_LOCAL_PG_PORT", "5440"))
DB_NAME = "foodsafe"
DB_USER = "postgres"


def database_url() -> str:
    return f"postgresql://{DB_USER}@127.0.0.1:{PORT}/{DB_NAME}"


def _exe(name: str) -> str:
    return name + (".exe" if os.name == "nt" else "")


def find_pg_bin() -> Path:
    """Directory holding pg_ctl, initdb and psql."""
    candidates: list[Path] = []
    if os.environ.get("PG_BIN"):
        candidates.append(Path(os.environ["PG_BIN"]))
    on_path = shutil.which("pg_ctl")
    if on_path:
        candidates.append(Path(on_path).parent)
    home = Path.home()
    candidates.append(home / "scoop" / "apps" / "postgresql" / "current" / "bin")
    for root in (os.environ.get("ProgramFiles"), "/usr/lib/postgresql"):
        if root and Path(root).exists():
            base = Path(root) / "PostgreSQL" if os.name == "nt" else Path(root)
            if base.exists():
                candidates += sorted(base.glob("*/bin"), reverse=True)
    for c in candidates:
        if (c / _exe("pg_ctl")).exists() and (c / _exe("initdb")).exists():
            return c
    sys.exit("PostgreSQL binaries not found. Install PostgreSQL (e.g. `scoop install postgresql`) "
             "or set PG_BIN to its bin directory.")


def _run(args: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, **kw)


def is_running(bin_dir: Path) -> bool:
    if not DATA_DIR.exists():
        return False
    r = _run([str(bin_dir / _exe("pg_ctl")), "-D", str(DATA_DIR), "status"])
    return r.returncode == 0


def port_in_use() -> bool:
    import socket
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def cmd_up() -> None:
    bin_dir = find_pg_bin()
    LOCAL_DIR.mkdir(exist_ok=True)

    if not (DATA_DIR / "PG_VERSION").exists():
        print(f"initialising a new cluster in {DATA_DIR}")
        r = _run([str(bin_dir / _exe("initdb")), "-D", str(DATA_DIR), "-U", DB_USER,
                  "--auth=trust", "-E", "UTF8", "--locale=C"])
        if r.returncode != 0:
            sys.exit("initdb failed:\n" + r.stderr)

    if not is_running(bin_dir):
        if port_in_use():
            sys.exit(f"port {PORT} is already used by another program. "
                     f"Set FOODSAFE_LOCAL_PG_PORT to a free port and retry.")
        print(f"starting PostgreSQL on 127.0.0.1:{PORT}")
        # stdout/stderr go to the log file, not to a pipe: a pipe would keep this
        # process waiting on the long-lived server.
        r = subprocess.run(
            [str(bin_dir / _exe("pg_ctl")), "-D", str(DATA_DIR), "-l", str(LOG_FILE), "-w", "-t", "60",
             "-o", f"-p {PORT} -c listen_addresses=127.0.0.1", "start"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if r.returncode != 0:
            tail = LOG_FILE.read_text(errors="replace")[-1500:] if LOG_FILE.exists() else ""
            sys.exit(f"pg_ctl start failed. Log tail:\n{tail}")
    else:
        print("already running")

    psql = str(bin_dir / _exe("psql"))
    base = [psql, "-h", "127.0.0.1", "-p", str(PORT), "-U", DB_USER, "-v", "ON_ERROR_STOP=1", "-tA"]
    exists = _run(base + ["-d", "postgres", "-c", f"SELECT 1 FROM pg_database WHERE datname='{DB_NAME}'"])
    if exists.stdout.strip() != "1":
        r = _run(base + ["-d", "postgres", "-c", f'CREATE DATABASE "{DB_NAME}"'])
        if r.returncode != 0:
            sys.exit("could not create database:\n" + r.stderr)
        print(f"created database {DB_NAME}")

    os.environ["DATABASE_URL"] = database_url()
    sys.path.insert(0, str(REPO_ROOT))
    from scripts import bootstrap_db
    print("applying schema (schema.sql + every migration)")
    old_argv = sys.argv
    sys.argv = ["bootstrap_db"]
    try:
        code = bootstrap_db.main()
    finally:
        sys.argv = old_argv
    if code:
        sys.exit("schema bootstrap reported problems (see above)")
    print(f"\nready. DATABASE_URL={database_url()}")


def cmd_down() -> None:
    bin_dir = find_pg_bin()
    if not is_running(bin_dir):
        print("not running")
        return
    r = _run([str(bin_dir / _exe("pg_ctl")), "-D", str(DATA_DIR), "-m", "fast", "-w", "stop"])
    print("stopped" if r.returncode == 0 else "stop failed:\n" + r.stderr)


def cmd_status() -> None:
    bin_dir = find_pg_bin()
    if not is_running(bin_dir):
        print(f"not running (data dir {'exists' if DATA_DIR.exists() else 'absent'}). Run: python -m scripts.local_db up")
        sys.exit(1)
    import psycopg2
    conn = psycopg2.connect(host="127.0.0.1", port=PORT, user=DB_USER, dbname=DB_NAME)
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
    print(f"running on 127.0.0.1:{PORT}, {cur.fetchone()[0]} tables")
    for t in ("enforcement_records", "rasff_notifications", "rasff_hazards", "state_sampling_annual",
              "pesticide_residue_annual", "localities", "pipeline_runs", "users"):
        try:
            cur.execute(f"SELECT count(*) FROM {t}")
            print(f"  {t}: {cur.fetchone()[0]}")
        except Exception:  # noqa: BLE001
            conn.rollback()
            print(f"  {t}: (missing)")
    conn.close()


def cmd_reset() -> None:
    cmd_down()
    if DATA_DIR.exists():
        shutil.rmtree(DATA_DIR)
        print(f"deleted {DATA_DIR}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["up", "down", "status", "url", "reset"])
    args = ap.parse_args()
    if args.command == "url":
        print(database_url())
        return
    {"up": cmd_up, "down": cmd_down, "status": cmd_status, "reset": cmd_reset}[args.command]()


if __name__ == "__main__":
    main()
