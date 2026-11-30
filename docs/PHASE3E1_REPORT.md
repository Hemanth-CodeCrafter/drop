# Phase 3E.1 — Flexible workspace and equipment assignment

Candidate based on uploaded merged main archive `drop-main (3).zip`, commit `fcbc221c9b9c01bc293f1a97a1650f257b841ff5`. The baseline contains revised Phase 3E. The earlier Phase 3D user-confirmed result was 113 backend + 20 frontend. The 126 + 33 Phase 3E source-test counts are a baseline inventory, not independent confirmation of its GitHub run.

## Approved functionality

- Site and shift are controlled choices. Environment and optional workstation are free-text fields with suggestions. Assigned operators can introduce new names within the selected open session. New environments are scoped to that site and workstations to the environment. The existing site/shift management permissions remain unchanged.
- The new workspace endpoint resolves normalized names, creates only missing entries, refuses inactive/ambiguous matches, and uses the existing catalogue transaction lock. It saves new catalogue entries before the generation preview. The actual preview remains non-mutating for task and operation records; generation confirmation still rechecks duplicates and preserves current-batch-only behavior.
- Physical UMI Left/Right, Trinet, SD cards and the session prefix have independent UI sections. Previous configurations can be loaded explicitly and physical values copied without a prefix. Same equipment may have a new prefix in another session. There is no new gripper name field.
- Within a session the existing allocation UUID is the stable identity. Prefix correction is allowed before first Start, including after generation, but not after execution (even if the first attempt aborted). Require no active selection/running attempt. Exceptional component or SD replacement keeps the allocation UUID and next sequence. The correction requires the prior snapshot, reason, authorization and idempotency key. Stale edits are rejected; previous tasks and device records are not rewritten.
- Permanent task IDs still assigned only at successful completion. A component replacement does not reset duplicate detection. Previous completed attempts keep their device snapshots. Newly aborted attempts also store the allocation device configuration at abort. Existing per-attempt Trinet/SD overrides at completion remain supported.

## API additions

- `POST /api/v1/sessions/{sid}/workspace`: `{environment_name, workstation_name}` (workstation nullable). Returns resolved environment and workstation rows; authenticated, session-authorized, open session, idempotent. Existing catalogue management endpoints remain supervisor/admin only.
- `GET /api/v1/sessions/{sid}/equipment-suggestions`: authorized read, up to 100 distinct recent configurations drawn from up to 200 site allocations. No prefix, sequence, operator, or task IDs included. Not a permanent global asset registry.
- `POST /api/v1/sessions/{sid}/grippers/{gid}/edit`: existing equipment fields plus `expected` (exact old prefix/UMI/Trinet/SD snapshot) and `reason`. Same allocation UUID/counter; audit old and new state. Execution lock before session lock. Existing create/list endpoints remain.

## Database and security

`0006_workspace_equipment` adds a defensive trigger on allocation prefix and component columns; reject actual changes in closed sessions, while selected/running, and reject prefix changes after first Start or consumed counter. All five prior migrations are unchanged. Existing task and batch constraints, permanent-ID trigger, history and audit protection are retained. No table rewrite or historical snapshot backfill. `runtime_grants.sql` adds only allocation-column UPDATE for prefix/UMI/Trinet/SD, explicitly revokes allocation UUID/session UPDATE and preserves previous grants. Direct SQL writes are not a supported workflow; API authorization, session lock, duplicate checks, reason and audit remain essential. Backend credentials are not exposed to the browser.

Before deployment: verified backup, stop writers, apply `alembic upgrade head` as migration owner, reapply restricted grants, verify DB role and restart compatible API/frontend. No destructive downgrade. `phase3e1_upgrade.sql` is an offline preview, not a second upgrade command.

## Explicit choices / limitations

1. Reuse the existing session-scoped allocation UUID, not a new cross-session asset master. Equipment suggestions are from the selected site's recent stored allocation configurations and require explicit selection; old prefix is never autofilled. Legacy shared catalogue environments/stations remain shared for compatibility, and ambiguous or inactive names require supervisor review rather than automatic merges.
2. Conservative in-session equipment reservation: normalized current UMI overlap and nonblank Trinet or a historical full UMI pair/Trinet cannot be registered under a separate allocation. Individual retired UMI components can be reused where they no longer overlap a current allocation and the old full pair/Trinet are not reused. If Trinet is legitimately shared between distinct allocations within the same shift, review this reservation policy before pilot. A complete change of every identifier cannot establish real-world hardware continuity automatically; use the existing allocation correction workflow.
3. New workspace names are saved before task preview. If generation is cancelled or fails, catalogue entries may remain; the UI explicitly says this. No material or task rows are created by preview, and operation presets still saved at confirmation. Workstation remains optional except where required by a title template.
4. Corrections require no active selection (even before Start). Release/finish the task first. No silent abort on equipment edit. Legacy attempts lacking device snapshots display unknown/not recorded instead of fabricating history. No new authentication or global catalogue administration permission. Execution interface remains Phase 3F.
5. PostgreSQL and full browser/React verification are pending. Local checks below do not establish production readiness.

## Verification

- 81 backend tests passed, 60 PostgreSQL skipped (141 collected), no failures. Seven new local cases and eight new integration tests; old migration-head assertion advanced and runtime permission test extended, not removed.
- Alembic single head 0006; full and incremental offline SQL generated.
- Strict standalone TypeScript API/helpers passed; 16 TS/TSX source/test modules syntax transpiled; nine independent Node assertion scenarios passed. Nine new Vitest cases written, not executed under Vitest locally. Full `npm run typecheck`, `npm test`, `npm run build` attempted: dependencies missing after install timed out. See TEST_RESULTS.txt.
- CI target: 141 backend + 42 frontend = 183 passing tests, no skipped tests, successful full frontend typecheck/build. CI must execute live PostgreSQL migration, permissions, concurrency, lifecycle and new equipment/workspace integration tests before merging.

Next: Phase 3F execution UI, server-time countdown, Pick/Start/Complete/Leave/Retake, separate tabs, switch notifications; then Phase 3G history, deferred 3C auth and 3H end-to-end testing.
