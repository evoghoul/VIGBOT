# Ponytail Shortcut & Debt Ledger

Generated via `/ponytail-debt` scan (`git grep -nE '(#|//|/[*]) ?(shortcut|ponytail):'`).
Security boundaries (auth/RLAC/validation, distress safety path & eval set, DB migrations, accessibility, live functionality) were implemented in full without shortcuts.

## Active Markers

- `BACKEND/app/database.py:887`, bounded 2-worker `ThreadPoolExecutor` for non-blocking analytics writes instead of external background workers. ceiling: single-process 2-thread backlog (~1k req/s burst on SQLite/Postgres). upgrade: swap to Redis/Celery async worker queue on multi-replica deployment.
- `BACKEND/app/middleware/security_middleware.py:40`, in-memory per-IP sliding window rate limiter (`_RATE_BUCKETS`, evicted >10k keys) instead of distributed cache. ceiling: single Uvicorn worker / single Render replica per-process memory. upgrade: move counters to Redis when scaling horizontally across multiple replicas.
- `BACKEND/app/security.py:19`, in-memory JTI token revocation blacklist (`_REVOKED_JTIS`, max 10k JTIs) and login lockout map (`_FAILED_LOGINS`). ceiling: single-worker in-process state (resets on container restart, max 10k active revoked JTIs). upgrade: persist to Redis or database table before scaling >1 worker/replica.

3 markers, 0 with no trigger.
