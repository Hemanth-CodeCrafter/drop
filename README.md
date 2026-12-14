# DROP — recording operations

DROP includes the operator workspace, recording, task history, workspace settings and manual Tracker export. See `CHANGELOG.md` for release history.

## Mobile recording

Start a recording to show the task title in black on white, with a compact timer and icon controls. The title adjusts to the available space. Use **Aa** to switch to a smaller title cap, and **Fullscreen landscape** to request fullscreen again.

On touch devices, **Try landscape when starting** is preselected. Browsers that allow orientation lock can rotate the recording screen. If the browser refuses, rotate the phone manually. Finishing or aborting brings back the usual recording controls.

For a separate phone, use the authenticated HTTPS frontend and API setup in `frontend/README.md`. The trusted local pilot binds to loopback and is for the device running the servers.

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

Local Compose credentials are for development only. `/health` is liveness, `/docs` exposes the API. Protected calls require valid Supabase token and active DROP profile. `scripts/demo_seed.sql` is optional disposable local provisioning (requires actual auth UUID); no public signup. Assign operators to sessions through existing administrative provisioning. Frontend setup: `frontend/README.md`.

Uvicorn validates runtime configuration at startup. Set `DATABASE_URL` in the
same shell and configure `SUPABASE_URL` for authenticated mode. With
`DROP_LOCAL_PILOT=1`, set `DROP_CORS_ORIGINS=http://127.0.0.1:5173`.
`/health` reports process liveness and does not verify database connectivity.

## Equipment and task workflow (all API paths under /api/v1)

1. Open/fetch session (date, shift, site). Task prefix is not a session-wide setting.
2. Assigned operator or supervisor/admin creates equipment allocation via `POST /sessions/{sid}/grippers` with e.g. `{"prefix":"B","umi_left":"31","umi_right":"32","trinet":"113","sd_cards":["21","E4","31"]}`. No gripper name. Trinet/SD optional and actual values may be overridden at Complete. Read allocations via GET. The allocation UUID and session remain fixed. Prefix corrections are allowed only before the first Start and with no active selection; exceptional component replacements keep the allocation UUID and counter, require a reason, and preserve recorded attempt devices.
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
export DROP_TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/drop_test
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

Site creation by supervisors and administrators is implemented in Phase 3D. Dashboard generation is implemented in Phase 3E; execution UI and abort notifications are implemented in the Phase 3F candidate. Reporting and browser verification remain upcoming. See the current report for provisional policies and detailed handoff.

## Phase 3D dashboard candidate
Apply `alembic upgrade head` to the database and reapply `backend/scripts/runtime_grants.sql` as migration owner. Three exact tracker site labels are seeded by migration 0005. Optionally apply `backend/scripts/tracker_shift_seed.sql` after confirming shifts, or configure site-specific shifts from the dashboard. Existing administrator-provisioned accounts and session assignments are required; no auth bypass. See `docs/PHASE3D_REPORT.md` for new API behavior, test results and rollout limitations.

### Phase 3E task generation (revised combined release)
Select an open working session and equipment, then enter an environment and optional workstation (see Phase 3E.1 below). Type any operation name or reuse a saved preset. Choose individual materials, two-item combinations or named roles independently. Enter one material per line (or one list per role), optionally customize the title with supported placeholders, preview server-calculated results and confirm. The server saves new operation presets only during confirmation and rechecks duplicates by normalized operation name across presets. A different operation is a different task. Successful confirmation clears material inputs and refreshes the dashboard. Existing operation-ID clients remain supported. Execution controls are included in the Phase 3F candidate.

Phase 3E itself did not require a new schema migration. Its operation and operation_role INSERT grants are preserved. Apply the additional Phase 3E.1 migration/grants below for the current release. See `docs/PHASE3E_REPORT.md` for Phase 3E history.

### Phase 3E.1 flexible workspace and equipment
- Environment and workstation fields accept free text with suggestions. New names are resolved/saved through `POST /api/v1/sessions/{sid}/workspace` when previewing; the subsequent generation preview remains read-only and no tasks are created until confirmation. Names are normalized on the server, new environments are bound to the session site and stations to their environment. Legacy shared definitions remain shared; ambiguous names are refused rather than silently merged.
- Register physical UMI/Trinet/SD details independently from the session prefix. `GET /api/v1/sessions/{sid}/equipment-suggestions` returns recent configurations at the selected site, without old prefixes. Copying a configuration never assigns a prefix.
- Correct an existing allocation through `POST /api/v1/sessions/{sid}/grippers/{gid}/edit` with its exact expected prior equipment snapshot and an explicit reason. A selection/running attempt must be released/finished first. Prefix is frozen after first Start, including aborted work. Hardware or SD replacement retains the allocation and its sequence; completed and newly aborted attempts retain recorded equipment. Legacy missing snapshots remain unknown.
- All writes require authentication, session authorization and the existing idempotency key mechanism. Site/shift management stays supervisor/admin only.
- New migration `0006_workspace_equipment` adds a defensive database trigger for equipment corrections. Backup and stop writers, apply `alembic upgrade head` as the migration owner, and reapply `backend/scripts/runtime_grants.sql` before starting this backend. Do not run the offline SQL as a second migration. No historical task, counter, or device row is rewritten. See `docs/PHASE3E1_REPORT.md` for implementation decisions and limitations.

### Phase 3F execution
Choose an available task from the dashboard to open a separate tab, set minutes/seconds and Start. Finish stops measured execution; confirm editable cycles and recorded minutes to commit the permanent ID. Abort requires no typed reason; Retake preserves a completed task ID. Refresh recovers server state. Apply migration 0007 and updated runtime grants before using this backend. Browser alarms depend on browser permissions and background execution policies. See docs/PHASE3F_REPORT.md.

### Phase 3G task history, corrections and recovery
Open **History** in the header, filter completed/aborted/incomplete/active selections by working date, site, shift, performer, equipment, operation or workspace, and open a task to inspect its attempt history. Corrections update only captured minutes and cycles on valid completed attempts, require reason and expected old values, and preserve original values in the audit. Operators can correct their own attempts directly; assigned supervisors and administrators can correct authorized attempts. Use Active selections and Recover abandoned selection to release or abort abandoned work; confirmed recovery is audited and preserves numbering/previous completed retakes.

**Deployment access change:** supervisors now require explicit `session_assignment` membership for existing sessions (history and legacy session-bound API paths). Newly created sessions assign their supervisor creator automatically, but no self-enrolment into existing sessions. Administrator/deployment owner must provision existing authorized memberships before rollout. No new schema migration; ensure head `0007_execution_finish`, reapply `backend/scripts/runtime_grants.sql` with migration owner, use restricted runtime credentials. See `docs/PHASE3G_REPORT.md` for provisioning example and actual test limits. CI target 162 backend + 60 frontend = 222; full browser and live DB verification remains pending.

## Browser integration (Phase 3H)
The independent `DROP browser integration` GitHub Actions workflow builds the
real UI and exercises six Playwright/Chromium journeys against FastAPI and a
fresh PostgreSQL instance with restricted runtime privileges. It uses synthetic
identity-provider responses and signed test tokens only; it does not add a
production auth bypass. See [local testing and safety instructions](e2e/README.md)
and [Phase 3H report](docs/PHASE3H_REPORT.md). The existing two CI workflows remain
required. Real Supabase login and physical-device alarm tests remain outstanding.
