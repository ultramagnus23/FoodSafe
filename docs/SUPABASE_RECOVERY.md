# Supabase: what is actually wrong, and how to fix it

Checked 2026-12-13.

## What I measured

| Check | Result |
|---|---|
| `https://afjyojgezahnqegezpsk.supabase.co/rest/v1/` | HTTP 401. The project exists and its gateway answers (a deleted project does not resolve). |
| Pooler `aws-1-ap-south-1.pooler.supabase.com:6543` with the `DATABASE_URL` in the local `.env` | The tenant is found, then `password authentication failed for user "postgres"`. |
| Scheduled `ingest.yml` on GitHub, last 6 runs (2026-12-07 to 12-11) | All succeeded. The GitHub secret `DATABASE_URL` still works. |
| `deploy-pages.yml`, last 3 runs | All succeeded (it reads the same database). |
| Supabase connector in this session | Lists one project, `vjxlpkqpwlgkdzheummp` (ap-northeast-2). It is not the FoodSafe project, so I did not touch it. |

So the cloud database is up. What is unreachable is this machine's local `.env`: its password
no longer matches. The app on Render may or may not have the right one; see step 3.

## What you do

1. **Find out which password is current.** Supabase dashboard, project `afjyojgezahnqegezpsk`,
   Project Settings, Database, Reset database password. Resetting is safe for the data and
   invalidates every copy of the old password, so do steps 2 to 4 right after.
2. **Local `.env`**: set `DATABASE_URL` to the Session pooler string from Project Settings,
   Database, Connection string, "Session pooler" (host `aws-1-ap-south-1.pooler.supabase.com`,
   port 5432, user `postgres.afjyojgezahnqegezpsk`), with `?sslmode=require`. Percent-encode any
   special characters in the password.
3. **Render** (`foodsafe-fll9`): Environment, update `DATABASE_URL` with the same string, keep
   `PYTHON_VERSION=3.11.9` and set `JWT_SECRET`. Save, which redeploys. Test
   `https://foodsafe-fll9.onrender.com/v1/meta/sources` (the first call after idle takes about a minute).
4. **GitHub**: `gh secret set DATABASE_URL` with the same string (Settings, Secrets, Actions), then
   run the `Ingest food enforcement data` workflow once with "Run workflow" and confirm it is green.
5. **Rotate `JWT_SECRET`** on Render at the same time. The old one was pasted in chat in September;
   rotating logs everyone out, which is fine.
6. If the dashboard shows the project as **Paused**, press Restore project and wait until it is
   Healthy before step 1. If it shows nothing for this ref, the project was deleted again:
   create a new one, then `python -m scripts.bootstrap_db` rebuilds the schema and the daily ingest
   refills it (nothing in the database is irreplaceable; every row comes from a public source).

## Until then

Everything runs on a local database: `python -m scripts.local_db up`. See the README.
The local database does not touch the cloud one, and the cloud one keeps ingesting on its own.
