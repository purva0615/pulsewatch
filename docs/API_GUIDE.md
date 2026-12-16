# API guide

Base URL `http://127.0.0.1:8001`. All `/api/` endpoints except `/api/login` require `Authorization: Bearer TOKEN`. Admin token has platform-wide scope. Tenant/app operator can mutate owned resources; viewer can only read (logout exception). Unauthorized object IDs return 404, not cross-tenant data. IDs are UUIDs. Times are UTC epoch seconds, ranges end-exclusive. All JSON inputs reject unexpected fields. Public health/readiness only.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /health, /ready | Liveness and database readiness |
| GET | /api/me | Authenticated identity |
| POST | /api/login, /api/logout | User session (login: username, tenant name/ID, password) |
| POST | /api/admin/register | tenant, application, optional telegram_chat; returns app key once |
| GET | /api/tenants | Admin tenant list |
| PUT | /api/admin/tenants/{tid}/telegram | Admin set destination |
| GET/POST | /api/admin/users | Admin list/create account; returns generated initial_password once |
| POST | /api/admin/users/{id}/memberships | Add membership |
| PATCH | /api/admin/memberships/{mid} | Enable/disable membership |
| POST | /api/admin/users/{id}/reset-password | Reset and revoke sessions |
| GET | /api/apps | Scoped applications |
| POST | /api/tenants/{tid}/apps | Create application (tenant-wide operator/admin) |
| GET | /api/keys | Safe metadata |
| POST | /api/tenants/{tid}/keys | Issue role/app scoped key |
| POST | /api/keys/{kid}/rotate | Rotate key, revoke old |
| DELETE | /api/keys/{kid} | Revoke key |
| GET/POST | /api/monitors | List/create monitors |
| PATCH | /api/monitors/{mid}/enabled | Pause/resume |
| PATCH | /api/monitors/{mid}/alerts | Mute/unmute new alerts |
| GET/POST | /api/monitors/{mid}/maintenance | List/create future window |
| DELETE | /api/monitors/{mid}/maintenance/{wid} | Delete future window |
| GET | /api/monitors/{mid}/checks | Bounded recent results (limit, before) |
| GET | /api/checks/{rid}/attempts | Per-attempt detail |
| GET | /api/monitors/{mid}/analytics?days=7 | Raw analytics 1–30 days |
| GET | /api/monitors/{mid}/rollups | Daily historical aggregates |
| GET | /api/incidents | Scoped incidents (open_only, limit) |
| GET | /api/incidents/{iid}/timeline | Incident events |
| POST | /api/incidents/{iid}/ack | Idempotent acknowledgement |
| GET | /api/notifications | In-app alerts |
| PATCH | /api/notifications/{nid}/read | Mark read |
| GET | /api/alert-queue, /api/alert-deliveries | External delivery state/history |
| GET | /api/audit | Audit events |
| GET | /metrics | Admin-only Prometheus-format counters |

Example monitor payload: `{"app_id":"<actual app UUID>","name":"Gateway health","url":"https://portfolio-ai-gateway-h5g3.onrender.com/health","interval":3600,"timeout":10,"retries":1,"expected_status":200,"failures_required":2,"successes_required":2}`. Defaults: interval 60, timeout 5, retries 1, 200, thresholds 2, alerts enabled. Interval 60–86400 sec, timeout 1–10 sec, retries 0–2, contains optional expected body substring (first 64 KiB), expected status cannot be redirect. URLs must be approved exact domains, no query, userinfo, fragment, nonstandard port. For live registration use `python -m scripts.register_gateway`, which never prints raw API keys.

Status codes: 401 invalid/revoked credentials, 403 wrong role, 404 missing or unowned resource, 409 conflict/quota, 422 input/target policy, 429 rate limit, 503 not ready. Local per-key limit 120 authenticated requests/minute; dashboard refresh uses multiple API requests so don't spam refresh.
