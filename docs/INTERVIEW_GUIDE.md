# Package 1 interview walkthrough

## Read in this order

1. `schema.py` + frozen migration: explain ownership, constraints and indexes.
2. `main.py`: walk a request from Bearer auth to identity, scope, role, DB-backed rate limit.
3. `service.py` schedule, claim, finish: draw transactions and network work outside locks.
4. `probe.py` + `security.py`: show validation, DNS pinning, deadline and retry policy.
5. `domain.py`: trace failure, repeated failure, success, repeated success, gap, stale event.
6. `alerts.py`: trace outbox recovery, retry and at-least-once delivery.
7. `metrics`: explain observed availability vs expected coverage; calculate sample percentiles.
8. `worker.py`: bounded asynchronous execution, separate API process and DB persistence.
9. `frontend/src/main.tsx`: role-aware UI, in-memory credentials and API-backed analytics.
10. `tests/test_platform.py`: show tenant, lease, transaction and incident evidence.

## Questions and answers

- Why PostgreSQL queue instead of Redis/Celery? Durable jobs + atomic updates in one store; simpler operations, lower cost at demo scale. Platform lock can bottleneck at high scale; split quotas/partition queues when justified.
- Why `SKIP LOCKED`? Concurrent claimers skip rows already locked; no waiting on those rows. Lease expiry allows crashed-worker reclamation. The test environment is SQLite, so actual PostgreSQL concurrency is not yet verified.
- How avoid stale workers writing? Compare current lease token and deadline under row locks; unique job/result slot prevents duplicate commits. Network GET can repeat; exactly-once execution is not claimed.
- What if the worker crashes after incident update but before alert send? Outbox row is in the same transaction. Another worker can claim it. External send is at-least-once because remote acknowledgement and DB commit cannot be atomic.
- Why two failure observations? Reduces false positives. Network retries within one observation do not artificially advance streak. Gaps and unknown reset streak, never resolve active incident.
- What does unknown mean? No reliable observation (unsafe target, missed slot, worker problem). Example: 7 successes, 1 failure, 2 unknown -> availability 87.5%, coverage 80%.
- How prevent SSRF? Deny-by-default domain allowlist, strict URL parsing/ports, validate every DNS result, connect numeric IP and validate TLS hostname, do not follow redirects or proxy. Test validates pinned argument; actual external TLS pending.
- How secure passwords/keys? Argon2id for low-entropy passwords; HMAC with separate secret for random high-entropy tokens. API keys are shown once. User sessions expire and can be revoked. Role+tenant+application identity scopes every operation.
- Why async probes but synchronous DB? Network waits overlap; database operations are in bounded thread pool calls, avoiding event-loop blocking. Transactions remain short. PostgreSQL pool size prevents unbounded connections.
- Can this claim 99.99% uptime? No. Measured check success and coverage are different; the hosted free tier has sleep/quota and scheduling constraints. No SLA.
- Is AI Gateway required for checks? No. Package 1 never calls inference. Package 2 AI processing will be a separate job queue and cannot block incident transitions/alerts.
- Why no automatic remediation? Read-only AI diagnostics avoid destructive tool execution. Actual AI work comes in Package 2.

## Resume evidence ledger

Use "implemented local multi-tenant uptime monitoring backend with durable scheduling, retries, incident deduplication/recovery, tenant-scoped API and dashboards" only after your local verification passes. This environment recorded 39 automated tests and 19 subtests (Linux/SQLite). Do not claim PostgreSQL runtime, hosted uptime, production throughput, external alert delivery or AI functionality until verified. No measured performance claim yet.
