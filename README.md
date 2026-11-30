# DROP — Phase 2.2 gripper allocation candidate

Backend only. Continues Phase 2.1 (75 tests passed in user-reported GitHub Actions run). Phase 2.2 local result: 57 passed, 30 PostgreSQL tests skipped. GitHub verification required; target 87 passed, no skips. See `docs/PHASE22_REPORT.md` and `CHANGELOG.md`.

## Setup
Python 3.12+, PostgreSQL 15+ (16 recommended), Supabase asymmetric JWT signing. From `backend/`:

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
Local Compose credentials are for development only. `/health` is liveness, `/docs` exposes the API. Protected calls require a valid Supabase access token and active matching `drop.app_user.auth_user_id`. `scripts/demo_seed.sql` illustrates administrator-controlled local provisioning using an actual Supabase auth UUID. Operator assignments are provisioned in `drop.session_assignment` outside the API pending final policy. No public signup.

## Gripper-specific workflow
1. Open/fetch working session (date, shift, site). Do not send a session prefix.
2. Supervisor/admin creates a gripper allocation with `POST /api/v1/sessions/{sid}/grippers`, e.g. `{"prefix":"B","umi_left":"31","umi_right":"32"}`. Read available allocations with GET on the same route.
3. Send `allocation_id` with environment, workstation, operation and materials to generation preview and generation batch endpoints. The selected allocation has its own duplicate scope and counter.
4. Start a task with `{"allocation_id":"<allocation UUID>","allocated_seconds":300}`. The first Start assigns B-01 or next B sequence. Subsequent starts on prepared retakes keep identity. The task UUID is distinct from human Task ID.
5. Complete using attempt UUID with optional cycles, captured minutes, SD cards and Trinet. UMI IDs are taken from allocation, conflicting supplied IDs rejected. Actual operator is the authenticated performer.
6. Retake with `{"allocation_id":"<allocation UUID>","expected_last":1}`. Same allocation prepares next attempt; different allocation creates a new Pending task under destination if not duplicate. Response includes `repeat_source_task_id` for this path. Start that new task separately with duration. A matching destination task must be opened rather than duplicated.
7. Task list supports `?allocation_id=<UUID>`. Task detail includes gripper allocation and attempt history. Write requests require `Idempotency-Key`; reuse same key and exact payload on retry, new key for new command.

Task titles use uppercase operation-specific templates. Configure e.g. `{operation} the {workstation} with {materials}` for Wiping. Choose a workstation for templates requiring it. No AI or material master. Historical titles stay unchanged.

## Verification
```sh
pytest -q -ra
# Only on an EMPTY disposable database, not production:
export DROP_TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/EMPTY_TEST_DB
export DROP_REQUIRE_POSTGRES=1
pytest -q -ra
# Offline SQL only, does not execute migration:
alembic upgrade head --sql
```
CI supplies PostgreSQL 16, requires integration tests and creates a temporary runtime role; use a disposable role-capable cluster. Test fixture migrates from revision 0001 through 0003. Recreate only disposable test DB before rerunning.

## Upgrade
Create `phase-2.2-gripper-identity` from verified Phase 2.1 main. Copy update-only archive contents into local clone, preserving `.git`. Review changes, commit, push, confirm all CI tests run before merge. If latest GitHub source differs from the Phase 2.1 archive, reconcile rather than overwrite unrelated edits. No tracked files need deletion. See `CHANGELOG.md`.

For existing data: backup and rehearse restore, stop writers, test staging upgrade, run `alembic upgrade head` as owner, then apply `scripts/runtime_grants.sql`. Old revisions 0001 and 0002 unchanged. Revision 0003 preserves IDs, title snapshots, attempts, counters and audit. Legacy physical equipment is not inferred: owner must verify before assigning it to old allocations; unknown equipment blocks new work in those allocations. Do not reset a live database. `docs/phase22_upgrade.sql` is an offline SQL preview.

Use separate migration owner and restricted runtime credentials (`MIGRATION_DATABASE_URL`, `DATABASE_URL`). Verify inherited role grants, Supabase Data API exposure, TLS/network, rate limits, live Supabase JWT key rotation and backups before production. Keep secrets outside GitHub and browser bundles. No frontend or production deployment yet.

## Phase 3B frontend foundation
Read-only frontend candidate in `frontend/`; see `frontend/README.md` and `docs/PHASE3B_REPORT.md`. Existing backend and migrations unchanged. Phase 2.2 GitHub baseline reported by user: 87 passed. Separate DROP frontend workflow installs dependencies, typechecks, runs Vitest and builds. Full frontend execution pending CI. The historical backend-only notes above describe Phase 2.2.
