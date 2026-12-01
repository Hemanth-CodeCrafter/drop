# Phase 3G — Task and attempt history, corrections and recovery

## Baseline and scope

Source: user-supplied `drop-main (6).zip`, GitHub archive comment commit
`9849e239f4dc69fcd8f7dd68f6ac3b7c59c01f42`. User confirmed 200 passing
Phase 3F CI tests (147 backend, 53 frontend). This report does not represent
that historical result as a fresh test of Phase 3G.

Approved: history access by role; completed tasks shown by default; aborted
attempts available within task history and via a filter; direct corrections by
operators (own attempts), supervisors (authorized sessions) and administrators;
no cross-session retake feature; supervisor/admin recovery of abandoned selections.

## Implementation

- `History` header link and separate historical task page; execution pages link to
  full attempt history. Date, site, shift, performing operator, environment,
  workstation, operation, equipment allocation, status and literal text search.
  Task ID, title, operation name and material name are searchable. Status defaults
  to completed, and the aborted filter means "has an aborted attempt" even for
  a task with a successful retake or earlier completion. Active selections have
  their own filter. List pagination is server-side (50 UI rows, API maximum 100),
  deterministic date/UUID order. Filter options are limited to visible history.
- Task list selects latest non-invalid completed attempt using a lateral query;
  voided/deleted tasks have no displayed effective productivity result. Attempt
  detail shows actual performer, allocated timer, Start/Finish/End, elapsed,
  operator-recorded captured minutes, cycles, device snapshots, and effective
  result. Unknown legacy device/measurement data stays unknown. IST display.
- Operator can see task/attempt outcomes in assigned sessions and own attempts in
  formerly assigned sessions. In the latter case, other operators' attempts and
  effective measurements are hidden. Correction history and edit permissions are
  restricted to the performing operator's own attempts, or scoped supervisor/admin.
- A valid completed attempt (including a historical non-effective completion)
  can have only its `cycles` and `captured_minutes` corrected. Both new values,
  expected current values, reason and idempotency key are required. Null legacy
  measures may be corrected. The original identity, timestamps, timer, performer,
  equipment snapshot and attempt state are unchanged. A changed field receives
  one `attempt_correction` row with old/new values, reason, author and server time;
  one audit event per command captures before/after. Measurements and correction
  records are committed atomically. Stale values return conflict. Correction of
  an older successful retake does not change which attempt is effective. Corrected
  effective values are available to future Phase 4 reporting. Closed sessions need
  not be reopened for corrections. Voided tasks remain excluded from productivity.
- Recovery is explicitly confirmed, shows selected operator/time and requires
  current selection UUID. Unstarted selection is released; a running or finished
  but unconfirmed attempt is aborted via existing state machine. First attempts
  return to available/incomplete; aborted retakes preserve the effective prior
  completion. No new ID is allocated. Recovery, abort and release are audited.
  Prepared but unstarted retake remains prepared after selection release, as in 3F.
- Existing global execution transaction lock and session row locks serialize
  recovery, correction and execution commands. Command keys use existing
  idempotency/replay authorization. The frontend keeps a key for retry of an
  identical payload while mounted. No change to timer or generation semantics.

## Role scope and deployment change (important)

There is no supervisor-to-site membership table. Existing `session_assignment`
rows are the authoritative authorization scope for supervisors, not a blanket
site-level permission. Administrators retain global access. To prevent the older
session/task APIs from bypassing the approved history scope, session-bound reads,
commands and replay checks now enforce supervisor assignment too. Existing
supervisors **must be provisioned for each authorized existing session** by the
trusted administrator/deployment owner. A supervisor who actually creates a new
session gets an audited creator assignment in the same transaction. A supervisor
cannot self-enrol into an existing session by calling Open again. Existing
site/shift/catalogue creation permission is unchanged. No general assignment
management endpoint is added; its UI remains deferred. A supervisor whose access
is revoked while working may need administrator recovery. Operator legacy rules
are unchanged (own history remains accessible via the new endpoints).

Example of trusted owner provisioning, after identifying and verifying the intended
session and supervisor UUIDs, not from browser/client code:

```sql
INSERT INTO "drop".session_assignment (session_id, user_id, assigned_by)
VALUES ('<authorized-session-uuid>', '<supervisor-user-uuid>', '<admin-user-uuid>')
ON CONFLICT (session_id, user_id) DO NOTHING;
```

Use actual internal DROP `app_user.id` values, not Supabase auth IDs. No blanket
assignment backfill is performed. Existing operator assignment process remains.
Runtime is granted INSERT on `attempt_correction` and only the three required
`session_assignment` columns for audited creator assignment. UPDATE/DELETE of
these records remains denied, and no arbitrary membership API is exposed. As
before, database owner or inherited privileges are outside the restricted-runtime
security boundary; do not expose runtime credentials or permit direct SQL writes.

## API additions (all authenticated)

- `GET /api/v1/history` — `limit`, `offset`, `date_from`, `date_to`, `site_id`,
  `shift_id`, `performer_id`, `environment_id`, `workstation_id`, `operation_id`,
  `allocation_id`, `status`, `search`; returns `items`, `has_more`.
- `GET /api/v1/history/filters` — scoped options.
- `GET /api/v1/history/tasks/{tid}` — context, attempts, devices, corrections and
  eligible recovery token.
- `POST /api/v1/history/tasks/{tid}/attempts/{aid}/correct` — body e.g.
  `{"cycles":9,"captured_minutes":3.5,"reason":"Wrong entry","expected":{"cycles":8,"captured_minutes":4}}`.
- `POST /api/v1/history/tasks/{tid}/recover` — `{"selection_id":"<current UUID>"}`.

All old route paths are retained. No cross-session copying/retake endpoint. No
schema migration is necessary: attempt_correction and session_assignment already
exist. Head remains `0007_execution_finish`; all seven previous migration files
are unchanged. Apply `alembic upgrade head` if required, provision supervisor
memberships, reapply `backend/scripts/runtime_grants.sql` as migration owner,
then deploy matching backend/frontend. Rehearse restricted-role access before pilot.

## Verification and remaining limits

- Actual local backend: 88 passed, 74 PostgreSQL tests skipped (no test DB).
  162 collected: 147 prior cases retained, 15 added (5 pure, 10 PostgreSQL).
  Existing pure authorization assertion and supervisor integration fixture setup
  were updated for the approved permission change; no prior test names removed.
  Restricted-role test extended to cover new privileges and commands.
- PostgreSQL SQL compilation of new scoped history queries exercised locally;
  this is not execution against PostgreSQL. Alembic single head and full offline
  SQL generation passed. Actual integration cases include history filtering,
  pagination, effective attempts, access through older paths, correction authors,
  closed-session correction, current-token recovery, retake preservation, races
  and replay after revoked access. They require GitHub Actions.
- Standalone strict TypeScript API/utilities check passed; 21 TS/TSX source/test
  syntax compilations passed. Seven standalone Node API assertions passed.
  Seven new Vitest cases written (60 expected total). npm installation timed out;
  full React typecheck and build stopped for missing vite/client types, Vitest
  executable missing. No fresh browser or full frontend verification claimed.
- CI acceptance target: 162 backend + 60 frontend = 222 tests, no failures/skips,
  full typecheck and production build. User's previous 200-test baseline is not a
  substitute for fresh CI. PostgreSQL runtime grants, query results, and concurrent
  transaction behavior must be verified by CI.
- Filter option lists and individual task's complete attempt history are not
  separately paginated; task list is. Pilot-scale, no performance benchmarking.
- Correction is supported through service/API, not direct SQL. Database owner can
  still alter data; restricted runtime audit rows are append-only. No new DB-level
  trigger forcing audit on arbitrary direct measurement SQL updates.
- No new auth simplification, reporting aggregation/export, issue management,
  assignment management UI, browser alarm guarantee, or production deployment.
  Phase 3C (deferred authentication), 3H browser integration, Phase 4 reporting,
  Phase 5 pilot remain. Review and explicitly test the new supervisor scope and
  provisioning process in CI/pilot before rollout.
