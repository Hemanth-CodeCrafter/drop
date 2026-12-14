# DROP changelog

## Operator interface — mobile camera recording

- Use a full-screen, high-contrast recording slate with an automatically sized title, a compact timer, and labelled icon controls.
- Let the operator request landscape on Start or during recording. Return to the regular layout after Finish or Abort, and support manual rotation when the browser declines the request.
- Allow long labels and forms to wrap on narrow workspace and history screens.

## Operator interface — history and workspace settings

- Keep search, status, and dates visible in History. Group the remaining filters and show how many are active.
- Make recording measurements, correction history, and manual Tracker copy distinct within the existing workflows.
- Label workspace setup and explain what forgetting a saved workspace clears.
- Default to one cycle per full 30 seconds of the selected countdown. Operators can edit the suggested count.

## Operator interface — workspace and recording

- Put the task queue beside generation on wide screens and ahead of setup on narrow screens. Keep site, session, gripper, and the next Task ID together above the queue.
- Show the recording stage, equipment, timer, and confirmation controls together, with attempt history alongside them when space allows.
- Apply charcoal, warm neutral, and deep blue styling, with text labels and distinct status treatments for recording and confirmation.

## Phase 3J — optional gripper switching and personal task queues

- Operators see the tasks they generated in the session queue and only their own recording measurements in History. Scoped supervisors and admins retain review access. Existing selections can be finished or released after upgrade.
- **Switch gripper** is available for an unselected, unnumbered task in an open session. Release the selection or end an interrupted attempt first. DROP creates a replacement on the destination gripper and archives the source and its attempts in one transaction. The source task links to the replacement.
- The replacement keeps the generator and material snapshot. No number is reserved until completion. Shared equipment uses its existing prefix and counter, and existing completed IDs remain intact. No schema migration is needed.

## Phase 3J — operator isolation and recording concurrency

- Bind browser API requests to the signed-in operator who created the client, including trusted local pilot mode. A mounted workspace cannot send its request with another operator's credentials during a sign-in transition.
- Browser coverage checks operator switching across tabs, restoration of each operator's draft, and competing completions of the same attempt. The database remains authoritative for recording results and Task ID numbering.

## Phase 3J — confirmation recovery

- Keep the submitted generation request and its idempotency key until confirmation returns. After reload, **Retry confirmation** sends the original batch request.
- Recover a recording result from the server after reload. If it is still awaiting confirmation, **Retry completion** uses the original captured minutes, cycles, and idempotency key for that attempt and selection.
- Browser tests interrupt requests before delivery and after the server has committed. They check task UUIDs, exact retries, recording values, and the counter. No database migration is required.

## Phase 3J — workspace recovery

- Restore working date, site, shift, session, and equipment in the same browser for the same operator and deployment. The API validates session access by ID independently of the session list page.
- Retain generation inputs for each session and equipment allocation. Use **Clear materials** to start with an empty material list or **Forget saved workspace** to remove that operator's saved context and drafts from browser storage.
- Workspace restoration makes read requests only. Task status, attempts, counters, and permissions stay server-owned. No database migration is required.
- The browser regression covers a completed recording followed by same-tab return, closing execution tabs, reloading the workspace, and checking task UUIDs and attempt counts across 20 recordings.

## Phase 2.2 — gripper identity candidate
Baseline Phase 2.1 full archive; user reported 75 passing tests on GitHub. Direct Git clone unavailable. New verification target: 87 tests, 0 skipped. Local result: 57 passed, 30 skipped. No deletions.

### Modified files
- `README.md` — updated setup/API/upgrade guidance
- `CHANGELOG.md` — this file
- `backend/app/models.py` — allocation model and allocation-scoped constraints
- `backend/app/services.py` — provisioning, independent counters, generation, repeat, equipment checks
- `backend/app/main.py` — gripper routes and required allocation selection
- `backend/app/domain/generation.py` — uppercase title generation and template validation
- `backend/scripts/runtime_grants.sql` — allocation permissions and revoke old counter permission
- `backend/scripts/demo_seed.sql` — descriptive title examples
- `backend/tests/test_domain.py` — updated expected uppercase titles
- `backend/tests/test_phase2.py` — contract and title tests
- `backend/tests/test_postgres.py` — migration fixtures, updated existing cases, nine new PostgreSQL cases
- `docs/DECISIONS.md`, `docs/SCHEMA.md`, `docs/ENGINEERING_PLAN.md` — Phase 2.2 precedence notes
- `docs/TEST_RESULTS.txt` — local output

### Added files
- `backend/migrations/versions/0003_gripper_identity.py`
- `docs/PHASE22_REPORT.md`
- `docs/phase22_upgrade.sql`

No tracked files removed. Existing migrations, CI workflow and historical reports unchanged. See prior Phase 2.1 report for previous release changes.

## Phase 3B — frontend foundation candidate
- Added `frontend/` (React/TypeScript/Vite/Tailwind, Supabase auth, read-only gripper-aware workspace, API client and tests).
- Added `.github/workflows/frontend.yml`, `docs/PHASE3B_REPORT.md`.
- Updated `.gitignore`, `README.md`, `CHANGELOG.md`.
- Backend and old migrations unchanged; no removed files. Full frontend dependency installation/build pending CI.


## Phase 2.3 — completion-based identity candidate

- Baseline: supplied Phase 3B full archive; user-reported merged main (87 backend + 9 frontend tests). Direct GitHub DNS lookup failed.
- Completion-only Task IDs, exclusive provisional Pick selection, automatic abort/release notification, assigned operator equipment entry, optional SD/Trinet defaults. Frontend remains read-only pending 3D–3F; auth simplification postponed.
- Local backend: 61 passed, 42 PostgreSQL tests skipped; target 103 passed in CI. Frontend: strict dependency-free TypeScript and 4 Node assertions passed; target 13 Vitest tests plus typecheck/build in CI.
- Migration 0004 preserves 0001–0003, requires no running attempts, and retains existing committed IDs. No tracked files deleted.

### Modified files
- `CHANGELOG.md`
- `README.md`
- `backend/app/domain/errors.py`
- `backend/app/domain/policy.py`
- `backend/app/domain/titles.py`
- `backend/app/domain/workflow.py`
- `backend/app/main.py`
- `backend/app/models.py`
- `backend/app/services.py`
- `backend/scripts/demo_seed.sql`
- `backend/scripts/runtime_grants.sql`
- `backend/tests/test_domain.py`
- `backend/tests/test_phase2.py`
- `backend/tests/test_postgres.py`
- `docs/DECISIONS.md`
- `docs/ENGINEERING_PLAN.md`
- `docs/SCHEMA.md`
- `docs/TEST_RESULTS.txt`
- `frontend/README.md`
- `frontend/src/api/client.ts`
- `frontend/src/api/types.ts`
- `frontend/src/features/workspace.tsx`
- `frontend/tests/foundation.test.ts`

### Added files
- `backend/migrations/versions/0004_completion_identity.py`
- `docs/PHASE23_REPORT.md`
- `docs/phase23_upgrade.sql`

See `docs/PHASE23_REPORT.md` for approved requirements, API contract, migration, verification limits and provisional engineering decisions.

## Phase 3D — Session dashboard (candidate)
- Add site catalogue configuration, tracker site seed migration, per-site environment/shift binding, session and task filters, server-side status totals.
- Add dashboard configuration and equipment entry forms, pagination, polling and active-task recovery link.
- Preserve Phase 2.3 execution rules; generation and execution UI deferred.
- Add 10 backend and 7 frontend tests; local 65 passed / 48 PostgreSQL skipped; full CI pending.
- See docs/PHASE3D_REPORT.md for compatibility decisions and limitations.

### PR #5 conflict reconciliation
- Compared the supplied main and Phase 3D branch snapshots; retained Phase 2.3 functionality and all existing test functions.
- User-reported Phase 3D CI: 113 backend and 20 frontend tests passed. Reconciliation local checks and limitations are recorded in docs/TEST_RESULTS.txt.

## Phase 3E — Dashboard generation and dynamic operations (combined revised release)
- Free-text task types, searchable saved presets, independent single/pair/role patterns, named roles and optional title templates.
- Server-side non-mutating preview, atomic preset creation on confirmation, idempotent generation and normalized operation-name duplicate protection across presets and cross-equipment repeats.
- Existing endpoints, migrations, runtime restrictions and regression tests retained; only operation/role INSERT grants added.
- Added 13 backend and 13 frontend test cases. Local backend: 74 passed, 52 skipped; full CI target 126 backend + 33 frontend.

## Phase 3E.1 — flexible workspace and equipment candidate
- Baseline: uploaded main commit `fcbc221c9b9c01bc293f1a97a1650f257b841ff5`, containing revised Phase 3E.
- Free-text environment/workstation entry with server-normalized session-scoped resolution, separate physical equipment/prefix form, previous equipment suggestions, stale-safe audited corrections and attempt snapshots.
- New additive migration `0006_workspace_equipment`; previous five unchanged. Narrow allocation-column update permissions with defensive trigger, no new general catalogue privilege.
- Backend 81 passed locally, 60 PostgreSQL tests skipped; 141 backend + 42 frontend tests expected on CI. Standalone strict TypeScript and nine Node assertions passed. Full frontend tests/typecheck/build blocked locally by unavailable npm dependencies. No files removed.

## Phase 3F — execution candidate
- Added operator countdown, separate Finish and Confirm, editable default cycles and rounded captured duration, abort, retake and cross-tab recovery.
- Added migration 0007, narrow runtime grants and regression tests; earlier migrations unchanged.
- Local backend: 83 passed, 64 skipped. Strict standalone TS and 11 Node assertions passed; full frontend and PostgreSQL CI pending. Target 200 tests. See docs/PHASE3F_REPORT.md.

## Phase 3G — task and attempt history candidate
- Baseline: merged Phase 3F `9849e23`, user-confirmed 200-test CI baseline.
- Added authenticated, role-scoped history list/options/detail with server pagination and effective attempt measures, direct audited measurement corrections, confirmed abandoned-selection recovery.
- Supervisor session scope now also enforced by older session-bound APIs; new session creator assignment audited. Existing supervisor assignments must be provisioned; no self-enrolment into existing sessions or arbitrary membership API.
- Existing migration head 0007 unchanged; reapply runtime grants for correction/creator assignment inserts. No files removed, no previous route paths or test names removed. 15 backend and 7 frontend cases added. Local 88 passed, 74 PostgreSQL skipped; standalone TS/API/syntax checks passed; full npm verification blocked. CI target 222. See `docs/PHASE3G_REPORT.md`.

## Phase 3H — browser integration candidate
- Baseline: merged Phase 3G `b23d0c4`, user-confirmed 222 passing tests.
- Added six real-application Chromium journeys, isolated PostgreSQL 16 CI with restricted runtime database role and synthetic signed-token authentication. No production source changes or removed tests.
- Local backend 88 passed/74 skipped; browser runner smoke and collection passed. Full app browser execution, PostgreSQL and frontend dependency-based checks pending CI. Target 162 backend + 60 frontend + 6 browser journeys (228). See `docs/PHASE3H_REPORT.md`.

## Phase 3I-A — operational improvements candidate
- Repeating expiry alarm; workstation-aware default titles and optional category title text.
- Batched generation inserts and fewer redundant execution refreshes/reads.
- Added regression tests; updated existing browser title expectations without removing scenarios.
- Authentication, migration head, runtime grants and CI workflows unchanged. See `docs/PHASE3I_A_REPORT.md` for limitations and verification status.

## Phase 3I-B (candidate)
- Optional loopback-only trusted local pilot, operator roster and automatic session enrollment.
- Separate pilot profiles, narrow optional provisioning function and explicit opt-in; normal JWT mode retained.
- Remember site/shift and selected operator; reuse existing equipment setup and suggestions.
- Added local transport, authorization, registration and enrollment regression coverage.

## Phase 3I-C — manual tracker copy and equipment recall (candidate)
- History selection and preview of 13-column UMI tracker TSV for one session, effective completed attempts and recorded device snapshots only.
- Browser-local advisory copied-task markers; explicit confirmation before repeating a copy. Manual paste remains operator-controlled.
- Optional per-operator/site physical equipment recall without historical prefix/counter reuse.
- 13 additional frontend unit cases and two extended browser journeys. No migrations, backend policy changes or automatic Google writes.
- See `docs/PHASE3I_C_REPORT.md` for mapping, limitations, rollout and verification.

## Phase 3I-E — Three-material combinations candidate
- New three-item option uses the existing unordered group generator with size 3; custom preset identity and persistence distinguish pairs and triples while preserving legacy request hashes.
- Saved presets restore their group size. Three distinct materials required; existing 500-candidate cap retained.
- Operator-aware duplicate checks, shift handover and deletion inherited from corrected Phase 3I-D. No migration or grants changes.
- Local: 111 backend passed, 78 database-dependent skipped; standalone TypeScript and Node checks passed. Full CI pending (target 281 tests). See `docs/PHASE3I_E_REPORT.md`.

## Phase 3I-F — Repeated material combinations candidate
- Opt-in repetition for two- and three-item combinations; arbitrary material names and existing title controls retained.
- Repetition is saved with the operation preset; duplicate signatures retain every occurrence, independent of order and preset settings.
- Migration `0009_material_repetition` adds preset repetition and material quantities with backward-compatible defaults. Existing material uniqueness, task IDs, historical recordings and runtime permission scope are retained.
- Cross-gripper repeats retain quantities; manual tracker exports include explicit quantities for repeated materials.
- New regression tests cover counts, normalization, legacy signatures, saved presets, operator scope, deletion/regeneration, history, and export. See `docs/PHASE3I_F_REPORT.md` for deployment and verification limits.
