# PulseWatch — Package 1: complete non-AI monitoring platform

A separately deployed multi-tenant monitoring platform for the AI Gateway / PulseWatch / Finance App portfolio. Package 1 is an integrated local implementation; **not a production deployment**. The AI modules are deliberately reserved for Package 2. Actual Finance App registration awaits Project 3.

## Windows quick start (CMD)

Prerequisites: Python 3.13 with `py` launcher, Node.js 22 LTS (22.12+), npm, Git. No Docker, local LLM, Redis, PostgreSQL installation or paid service required to run the local demo. SQLite is used only for local development and the isolated tests. PostgreSQL is the production database and is supported via SQLAlchemy/psycopg; execution has not yet been verified in this environment.

Extract this ZIP into a **new** directory; do not overwrite your AI Gateway repository or `.env`. Open Windows CMD in the extracted project directory.

```cmd
setup.cmd
start.cmd
```

Wait for the API window to say `Application startup complete`. Run this in the original CMD window:

```cmd
verify.cmd
```

This single command writes `verification.txt`: dependency check, Python compilation, isolated SQLite tests, React build, migration revision, local API/dashboard smoke, real AI Gateway registration and recent check persistence. It registers the actual public gateway `/health` and `/ready` URLs in the local DB with an independent client key, at **3600-second intervals** by default. The worker may need up to 75 seconds to record its first observations. Failure/unknown is reported as such; cold-start timeouts are possible. If you have already registered monitors with a different interval, the script does not silently change them. Do not run continuous minute-level monitoring of Render free services. Stop both API and worker with Ctrl+C after the demo to avoid keeping the free service awake or consuming its quota.

Open http://127.0.0.1:8001. For the admin token, privately run:

```cmd
.venv\Scripts\python.exe -m scripts.credentials
```

Paste the token in the dashboard. Do not send the token, `.env`, key files, Telegram token, or any real passwords to chat or commit them. To switch to the AI Gateway client dashboard, sign out and use the key stored in `data\gateway-client-key.txt` (open privately, never paste into verification.txt). You can create a viewer/operator password account in Administration and sign in using username + tenant + generated password. No keys or passwords are persisted in browser storage.

### Optional Telegram alerts

In-app alerts work without any external credentials. To use Telegram, obtain a bot token from Telegram BotFather and an authorized chat ID, configure `PW_TELEGRAM_TOKEN` in `.env`, set the tenant chat ID in the admin dashboard, then restart the worker. The bot must already be allowed to message the chat. External sends require explicit configuration. No notification is sent by setup. Pending deliveries keep the chat ID snapshot from the event; changing destination affects new alerts, not already queued ones. Do not enter anyone else's chat. No actual Telegram send has been verified here.

### PostgreSQL and GitHub

Keep the local DB for now. Do not provision cloud resources before Package 3 free-tier/account review. If you already have a dedicated disposable PostgreSQL database, set `PW_TEST_DATABASE_URL` to a `postgresql+psycopg://...` URL with a database name ending `_test` and run `.venv\Scripts\python.exe -m pytest -q`. Tests require the database to be empty and create/drop the PulseWatch schema; **never use production, AI Gateway or Finance App DB**. Windows/Linux and PostgreSQL service CI workflow is included, but not run on GitHub yet. PostgreSQL production TLS must use verified certificates; `.env.example` uses local SQLite only.

Create an independent empty GitHub repository named `pulsewatch` (do not initialize README), then:

```cmd
git init
git branch -M main
git add .
git diff --cached --stat
git commit -m "Implement PulseWatch Package 1 monitoring platform"
git remote add origin https://github.com/purva0615/pulsewatch.git
git push -u origin main
```

Before commit, verify `.env`, `data/`, `.venv/`, `frontend/node_modules/`, and `verification.txt` are ignored. Commit the npm-generated `frontend/package-lock.json` after successful setup. Direct dependency versions are specified; transitive dependency lock generation and audit are pending.

## Included

- FastAPI, SQLAlchemy Core 2.0, Alembic initial frozen migration and 21 database tables.
- Separate tenants and apps, HMAC-hashed API keys, issue/rotate/revoke, password-based dashboard accounts (Argon2id), membership roles and revocable eight-hour sessions. Admin is a separate secret. All API data is scoped by authenticated identity; composite database ownership constraints for core relationships.
- Async HTTP/HTTPS monitoring; exact approved hosts, all DNS answers validated, numeric IP-pinned TLS, bounded reads and deadlines, no redirects or proxies. HTTPS-only by default and required in production. Public HTTP opt-in only in local mode. GET only, no secret query strings or custom headers.
- Durable scheduling with UTC slots, row locks, leases/fencing, bounded retries, global/per-tenant claim limits, crash recovery and missed-check classification. One outstanding job per monitor. Raw attempts and results are separate.
- Consecutive failure/recovery state machine, deduplication, acknowledgement, timelines, flapping flag, pause/resume and maintenance windows. Alerts can be muted per monitor. In-app alerts and transactional Telegram outbox with retry/dead-letter states and history.
- Observed availability, coverage, nearest-rank P50/P95/P99, MTTR, incident time in range, failure distribution, raw check history, daily rollups, raw-result and rollup retention. Gap-aware metrics use active schedule segments; no fabricated success during worker downtime.
- React/TypeScript/Vite administrator and tenant dashboard with CSS and SVG charting, plus JSON APIs, audit logs, structured worker logs and Prometheus-format counters. Plain CSS/SVG chosen over Tailwind/Recharts to minimize dependencies without reducing the analytics scope.
- Combined Windows scripts, isolated test suite, GitHub CI configuration, documentation, gateway registration and smoke scripts.

## Important limits and open verification

Local verification performed in Linux Python 3.13.5: 39 passed, 19 subtests passed; SQLite Alembic upgrade/downgrade/re-upgrade; PostgreSQL DDL compiled, not executed; TSX and Vite configuration syntax parsed by TypeScript, not full type checking or production build. npm could not resolve its registry in the build environment. Windows setup, browser rendering, PostgreSQL locking under real contention, public HTTPS/TLS probes, actual Telegram delivery, GitHub CI and deployment are unverified. No cloud services were created, no keys issued in the real AI Gateway, and no LLM calls made. See `docs/VERIFICATION.md`.

This project uses explicit quotas and allowlisted target hosts; it is not a general public URL scanner. Only approved public health URLs should be monitored. SQLite tests exercise behavior, not PostgreSQL lock semantics. The app-level tenant scope is not database row-level security; database RLS is a possible additional production defense and remains a Package 3 hardening/verification item. A local per-IP admission limiter plus a database-backed authenticated fixed-window limit are provided; distributed unauthenticated edge protection must be configured before exposing the production API. No guarantee of continuous 24/7 free hosting or notification delivery. Current DB uses seconds-resolution timestamps, exact raw analytics for at most 30 days, daily percentiles cannot be averaged into a larger-window percentile. Retention runs when the worker runs, not when asleep. Incident duration is observation-based and not exact downtime. Telegram sends are at-least-once with possible duplicates. No retry across different DNS IPs in one attempt. One fixed Telegram destination per tenant; existing outbox destinations are immutable.

Package 2: AI Gateway AI client, incident analysis, runbook RAG, tools/agents, anomaly detection, AI queues/limits/dashboard and tests. Package 3: Docker/hosted scheduler/deployment, real PostgreSQL and external integration verification, production hardening, benchmark, final documentation and interview evidence. Finance App connects when built. No planned feature is claimed as verified before the corresponding test.

See `docs/ARCHITECTURE.md`, `docs/API_GUIDE.md`, `docs/VERIFICATION.md`, `docs/INTERVIEW_GUIDE.md`.

## Package 3 deployment
See [Package 3 deployment and interview guide](docs/PACKAGE3.md). The same-origin React dashboard is built inside the Docker image; free hosted scheduling uses authenticated hourly batches rather than a continuous process. Local Package 2 data is preserved; hosted PostgreSQL starts independently. Run `upgrade-package3.cmd` and `verify-package3.cmd`; the report is written to Downloads. Live cloud, CI and provider inference require account-side verification.
