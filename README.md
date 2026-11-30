# DROP — Phase 2 implementation candidate

Continues the supplied Python domain foundation. Backend only. This is **not a certified production release**: live PostgreSQL and Supabase verification are pending. See `docs/PHASE2_REPORT.md` for scope, decisions and limitations.

## Local setup

Requirements: Python 3.12+, PostgreSQL 15+ (16 recommended), and a Supabase project using asymmetric JWT signing. From `backend/`:

```sh
python -m venv .venv
# Linux/macOS: source .venv/bin/activate; Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
docker compose up -d
export DATABASE_URL=postgresql+psycopg://drop_local:drop_local_only@127.0.0.1:5433/drop_dev
alembic upgrade head
export SUPABASE_URL=https://YOUR-PROJECT.supabase.co
export DROP_CORS_ORIGINS=http://localhost:5173
uvicorn app.main:app --reload
```

The Compose credentials are local-only; do not deploy them. `/health` is a liveness endpoint, not a DB readiness probe. `/docs` exposes the API contract. Protected endpoints require a Supabase access token and an active matching `drop.app_user.auth_user_id`. Create users and catalogue data using an administrator-controlled migration/SQL process; `scripts/demo_seed.sql` illustrates local-only initialization with an actual Supabase user UUID. Operator assignments are provisioned in `drop.session_assignment` by an administrator outside the API until ownership rules are approved.

For managed deployment, set `MIGRATION_DATABASE_URL` to the migration owner connection, `DATABASE_URL` to a separate restricted runtime login, and apply `scripts/runtime_grants.sql` as owner after creating the `drop_runtime` login. Verify grants, inherited memberships, Supabase Data API exposure, network/TLS configuration and backup restore separately. Use direct or session-mode PostgreSQL connectivity, not a browser key. JWT signing must be RS256/ES256. No legacy shared-secret fallback.

## Tests

```sh
pytest -q
# Run on a separate empty disposable database, never production:
export DROP_TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/EMPTY_TEST_DB
pytest -q -m postgres
# Offline SQL generation (does not execute migration):
alembic upgrade head --sql
```

Integration tests create the initial schema and intentionally refuse a database that already has the DROP schema. Recreate the test database before another full integration run. GitHub Actions provisions PostgreSQL 16 when the repository is pushed; the workflow has not run in this environment.

## Command usage

Write commands require `Idempotency-Key`. Reuse the same key and request payload on network retry; use a new key for a new action. Preview is read-only. Generate currently takes one operation per batch. Start requires `allocated_seconds` for a new attempt; Retake prepares an attempt and optionally overrides its allocation, then Start activates it without a second attempt or ID. Complete uses the attempt UUID and optional cycles, captured minutes, and device metadata. A task UUID is distinct from its human Task ID.

No public sign-up, no frontend, no automatic workbook import, no background services. The original ZIP and workbook are not modified.
