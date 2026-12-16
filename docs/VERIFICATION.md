# Package 1 — combined verification report

Environment: Linux container, Python 3.13.5, Node 22.16.0, TypeScript 5.8.3 global syntax transpiler. No cloud provisioning or LLM use.

| Check | Result |
|---|---|
| Pytest local isolated SQLite suite | 39 passed, 19 subtests passed (5.48 s on final recorded run) |
| Python compilation | Passed |
| SQLite Alembic upgrade, downgrade, re-upgrade | Passed; revision 0001 (head) |
| PostgreSQL dialect DDL generation | Passed for 21 tables; not executed |
| React TSX and Vite syntax transpilation | Zero diagnostics; not full type checking or build |
| npm install / full React build | Blocked: registry.npmjs.org DNS EAI_AGAIN |
| PostgreSQL actual server concurrency | Not run: no PostgreSQL server or psycopg driver here; CI job included |
| Windows setup | Not run here |
| Real public TLS/DNS probe | Not run; mocked DNS and transport tests only |
| Actual client registration and dashboard smoke | Pending on your local running instance via verify.cmd |
| Telegram send | Not run; fake delivery results tested |
| GitHub CI and hosted deployment | Not run |

Tests cover pure transitions, URL policy, public-IP restrictions, tenant isolation, scoped keys, revocation, viewer restrictions, user sessions and reset, concurrent scheduler/claim behavior under SQLite write serialization, stale fencing, failure/recovery/dedup, flapping, acknowledgement, retries, missed coverage, maintenance overlap, paused work, expired slots, database foreign keys, authenticated rate limit, DNS pin argument, and mocked redirect transport. SQLite does not establish PostgreSQL SKIP LOCKED behavior. Full browser and network integration remain separate.

Run setup.cmd -> start.cmd -> verify.cmd. Send only verification.txt (never .env or key files). Live external target status and local persistence are reported separately. Tests never touch the local configured database; optional PostgreSQL test URL is explicit and must be disposable. A successful external check is not a 24/7 SLA.
