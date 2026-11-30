# DROP — Phase 2.3 candidate, with Phase 3B frontend foundation

Backend identity and equipment workflow refined from the merged Phase 3B baseline. Prior user-reported CI: 87 backend + 9 frontend tests. Current local backend: 61 passed, 42 PostgreSQL skipped. Current CI target: 103 backend + 13 frontend tests, full frontend typecheck/build. See `docs/PHASE23_REPORT.md`, `docs/TEST_RESULTS.txt`, `CHANGELOG.md`.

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

Local Compose credentials are for development only. `/health` is liveness, `/docs` exposes the API. Protected calls require valid Supabase token and active DROP profile. `scripts/demo_seed.sql` is optional disposable local provisioning (requires actual auth UUID); no public signup. Assign operators to sessions through existing administrative provisioning. Frontend setup: `frontend/README.md`. Current UI is read-only; full dashboard and execution workflow are upcoming. Authentication simplification deferred, not disabled.

## Equipment and task workflow (all API paths under /api/v1)

1. Open/fetch session (date, shift, site). Task prefix is not a session-wide setting.
2. Assigned operator or supervisor/admin creates equipment allocation via `POST /sessions/{sid}/grippers` with e.g. `{"prefix":"B","umi_left":"31","umi_right":"32","trinet":"113","sd_cards":["21","E4","31"]}`. No gripper name. Trinet/SD optional and actual values may be overridden at Complete. Read allocations via GET. Equipment prefix and UMI pair are fixed for the allocation.
3. Generate preview and commit using `allocation_id`, environment, workstation, operation and only current batch materials/role materials. All generated tasks have no permanent ID. Duplicate scope includes session, equipment allocation, environment, workstation, operation, normalized materials. Role-based Water/Kettle is one task. No AI or material master.
4. `POST /tasks/{tid}/pick` (no body), choose any available task. Returns `selection_id`, `provisional_task_id`, `provisional_title` (e.g. B-53 WIPING THE CONVEYOR TABLE WITH YELLOW NAPKIN), `notice`. The provisional number is not permanently assigned. Switching a running task aborts the previous attempt and returns a notification; incomplete unnumbered tasks are available again. One active selection per equipment and operator is the chosen pilot policy.
5. `POST /tasks/{tid}/start` with `{"allocation_id":"<UUID>","selection_id":"<current Pick UUID>","allocated_seconds":300}`. Start records server timestamps only. Stale token is rejected. Retake duration behavior unchanged. No automatic timer completion.
6. `POST /attempts/{aid}/complete` with optional cycles, captured minutes, device. The first successful completion permanently commits next Task ID and increments the independent allocation counter. UMI values from allocation; actual performer credited, not the supervisor who fills metadata. Retakes keep permanent ID. Aborted unfinished attempts remain audit/history but are not completed results.
7. `POST /tasks/{tid}/leave` with `{"selection_id":"<current Pick UUID>"}` releases selection or aborts running attempt. A subsequent Pick can use same provisional number. Browser tab close alone does not abort server work. `GET /me` has active_selection; `GET /tasks/{tid}` has current owner's selection/provisional fields. Read-only page links don't yet invoke Pick.
8. `POST /tasks/{tid}/retake` with `{"allocation_id":"<UUID>","expected_last":1}` prepares an attempt on original equipment, or creates a new Pending task under different equipment if not duplicate. Pick and Start separately. Historical IDs and titles remain immutable.

Write requests require `Idempotency-Key`. Reuse exact key/payload for retries; new intentional action gets new key. After a stale response refetch authoritative state. A task UUID is not its human Task ID.

## Verification

```sh
# backend/
pytest -q -ra
# Use EMPTY disposable PostgreSQL 15+ DB, NOT production:
export DROP_TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/EMPTY_TEST_DB
export DROP_REQUIRE_POSTGRES=1
pytest -q -ra
# Offline SQL only, not a live migration:
alembic upgrade head --sql
```

GitHub Actions supplies PostgreSQL 16 and requires all integration tests to execute. Test fixture upgrades 0001 through 0004. From `frontend/`: `npm install`, `npm run typecheck`, `npm test`, `npm run build`. Expected CI: 103 backend + 13 frontend tests. Full PostgreSQL and npm verification pending.

## Upgrade from verified Phase 3B

Create branch `phase-2.3-completion-identity` from current merged main. Apply update-only archive inside local repo preserving `.git` and unrelated changes. Review diffs, commit and publish. Confirm both CI workflows before merge. No tracked files removed. Actual GitHub source clone unavailable; compare if main contains independent changes.

For an existing database: backup and rehearse restore, stop writers, finish or explicitly abort all in-progress attempts before upgrade; migration 0004 rejects running work. Run `alembic upgrade head` as migration owner; apply updated `scripts/runtime_grants.sql` after migration. Previous 0001–0003 immutable, existing permanent IDs, counters, titles, attempts and audit preserved. No destructive downgrade; restore verified backup if needed. `docs/phase23_upgrade.sql` is offline preview. No reset of live data.

Use separate migration owner and restricted runtime credentials (`MIGRATION_DATABASE_URL`, `DATABASE_URL`). Verify inherited permissions, private schema/Data API exposure, TLS, rate limits, live Supabase JWT key rotation and backup recovery before production. Keep secrets out of Git and browser bundles. No production deployment yet.

Site creation by supervisors and administrators is implemented in Phase 3D. Dashboard generation is implemented in Phase 3E; execution UI, operator-visible abort notifications, reporting, and browser tests remain upcoming. See the current report for provisional policies and detailed handoff.

## Phase 3D dashboard candidate
Apply `alembic upgrade head` to the database and reapply `backend/scripts/runtime_grants.sql` as migration owner. Three exact tracker site labels are seeded by migration 0005. Optionally apply `backend/scripts/tracker_shift_seed.sql` after confirming shifts, or configure site-specific shifts from the dashboard. Existing administrator-provisioned accounts and session assignments are required; no auth bypass. See `docs/PHASE3D_REPORT.md` for new API behavior, test results and rollout limitations.

### Phase 3E task generation (revised combined release)
Select an open working session and equipment, then an environment and optional workstation. Type any operation name or reuse a saved preset. Choose individual materials, two-item combinations or named roles independently. Enter one material per line (or one list per role), optionally customize the title with supported placeholders, preview server-calculated results and confirm. The server saves new operation presets only during confirmation and rechecks duplicates by normalized operation name across presets. A different operation is a different task. Successful confirmation clears material inputs and refreshes the dashboard. Existing operation-ID clients remain supported. Execution controls remain deferred to Phase 3F.

No new schema migration; reapply `backend/scripts/runtime_grants.sql` as migration owner before running revised API against a restricted runtime account. Only INSERT access to operation and operation_role is added. Existing authentication, assignment requirements and site-management permissions remain intact. See `docs/PHASE3E_REPORT.md` for limitations and test results.
