# Architecture and engineering decisions

## Processes and ownership

Browser (React) -> FastAPI JSON API -> independent DB. Scheduler and async worker process -> same PulseWatch DB. Worker -> validated public target. Incident transaction -> in-app notification + outbox -> bounded Telegram delivery. There is no LLM import or dependency on AI Gateway for monitoring; it is just a monitored public target. Package 2 will add an independent AI job queue and gateway client. No DB is shared across projects.

| Module | Responsibility |
|---|---|
| config.py | Validate secrets, approved hosts, resource quotas, production DB policy |
| schema.py, migrations | Core relational model, frozen initial revision |
| db.py | Transaction boundary, PostgreSQL row locks, SQLite write serialization, upsert |
| main.py | API contracts, auth, scoped authorization, registration, dashboard serving |
| service.py | Scheduling, leases, fencing, transactional state machine/alerts, analytics |
| domain.py | Pure incident transitions, stale/gap handling |
| security.py | URL parsing, HMAC key hash and public IP policy |
| probe.py | Async DNS and pinned HTTPS, bounded reads, retry |
| alerts.py | Persistent alert leases, retry and external send |
| worker.py | Batch orchestration, retention, async work |
| frontend/src/main.tsx | Role-scoped dashboard and workflows |

## Core schema

Tenant -> applications -> monitors. Tenant -> API keys and memberships -> sessions; user -> memberships. Monitor -> schedule segments, maintenance windows, jobs, results -> attempts, incidents -> timeline/notifications -> outbox -> deliveries, daily rollups. Audit and rate-limit tables track actors. Core monitor child tables have composite foreign keys tying tenant/app/monitor together, incident child tables tie tenant/app/incident. Key digests and usernames unique; (monitor_id, slot) unique on jobs/results; partial unique index on open incidents. Each monitor owns one state record (columns in monitors rather than separate table). `platform_settings` singleton serializes quota admission and distributed claim capacity at small scale.

## Job execution

Scheduler takes row locks on due monitors (`FOR UPDATE SKIP LOCKED` on PostgreSQL). It skips monitors with active jobs and creates at most the latest due slot. Schedule segments are the source of expected slot counts; if the scheduler is asleep, coverage still falls. A maintenance slot is skipped and breaks streaks without falsely closing an incident. Claim takes platform lock, counts unexpired running jobs, applies per-tenant limits, locks candidates, assigns 45-second lease and random fencing token. Probe outside the DB transaction. Finish takes monitor lock then job lock, checks token and lease, discards stale writes, and persists results/attempts/state/incident/notification in one transaction. A lease can be reclaimed after worker failure; external probes may repeat, but accepted result is unique. Crash after transaction commit is harmless to state. Late checks become unknown, not failed. Multiple retries are one observation. Alert leases and outbox separate network actions from incident transaction. A crash after Telegram accepts but before DB commit can cause duplicate delivery; no exactly-once claim.

## Security boundary

Admin token separate from key pepper; issued API/session credentials random 256-bit and HMAC-SHA256 digested; user passwords random and Argon2id hashed. Dashboard sessions expire after 8 hours, one active session per membership; disabling membership/resetting password revokes sessions. Roles enforced at API and queries; keys can be app-scoped or tenant-scoped. Use only admin-approved domains, DNS answer validation and TLS hostname verification after pinning numeric IP, strict port, no credentials/query/redirect/proxy, bounded time/headers/body. Unauthenticated per-IP in-process rate limiting is defense-in-depth only; authenticated fixed-window counts atomic in DB. Never log headers or secrets. Public endpoints `/health` and `/ready` intentionally expose no private data. UI stores credentials in memory, not local storage; same-origin deployment avoids CORS. RLS and production edge restrictions require further validation; composite FKs are not a replacement for scoped authorization.

## Analytics

Expected slots = sum of slots in enabled schedule segments within requested range minus merged maintenance overlaps. Observed = successes + failures. Missing / unknown = expected - observed. Availability = successes / observed. Coverage = observed / expected. Null when denominator is zero. Raw successful latency samples use nearest rank percentiles. MTTR = mean observed open-to-resolved duration for incidents resolved in window. Incident time in range clips each incident to query boundaries and is not exact physical downtime. Daily rollups preserve counts and daily percentiles; do not average percentiles. Daily retention is local-worker dependent.

## Free tier

No new provisioning in Package 1. SQLite local mode is free and does not require service accounts. Existing gateway is monitored at one-hour intervals in the smoke script, only while worker is running. Render shared free hours and cold starts mean continuous hosted monitoring of all projects cannot be promised. Package 3 will recheck current provider limits, account usage and scheduler feasibility before provisioning, and report missed checks. No paid fallback.
