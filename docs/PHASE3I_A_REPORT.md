# Phase 3I-A — operational improvements candidate

Baseline: supplied merged Phase 3H archive `drop-main (8).zip` (user-reported main commit 861219f). First incremental candidate, not the complete Phase 3I release. No file deletion, database migration, permission changes, dependency changes or CI workflow changes.

## Changes

- Expiry alarm repeats a short beep every 650 ms while the selected running attempt is expired. On confirmed Finish, Abort, or observed selection change, the interval and current oscillator are cleaned up. A rejected command or cancelled Abort does not stop the running alarm. Start arms Web Audio; after a reload, the operator may need to click Enable alarm sound again. Browser sleep, throttling, autoplay policy and muted hardware still limit alarm delivery.
- Default `{operation} {materials}` titles automatically append `ON THE {workstation}` when a workstation exists; custom templates retain their grammar. Optional object-category title text builds e.g. `{operation} THE Biscuits ON THE {workstation} USING {materials}` using the existing immutable operation-preset mechanism. Category text is title-only, not a duplicate identity dimension: use distinct full material names if different objects share variant names in the same operation/workstation. Existing historical titles are not rewritten. Material ordering remains canonical (Gold before Violet). Environment remains the area/ID; workstation is the actual surface (e.g. Sorting Table).
- Generation uses batched input/task/material inserts. Task UUIDs are allocated before inserting, and returned task rows are mapped back into original generation order by UUID. Existing transaction, session lock, constraints, duplicate checks, audit and idempotency are unchanged. PostgreSQL CI must validate the bulk path before adoption.
- Task detail reuses the session status read instead of querying it twice. After a successful execution command, the authoritative returned task detail is cached; other scoped queries are invalidated without blocking the command UI. The current task is not immediately re-fetched solely due to its own command. Polling, cross-tab notifications, server clocks and stale-selection protections remain active.

## Verification

- Local backend pytest: **90 passed, 75 skipped**. All skips are database-dependent; no disposable PostgreSQL server/URL configured here. Full CI target: 165 backend tests (previous 162 plus 3).
- Standalone TypeScript utility type-check and Node assertions passed; TS/TSX syntax transpilation passed for changed frontend screens and tests. Full frontend dependency install unavailable: offline cache lacked Supabase JS and online install timed out. Vitest and production build not executed. Target: 64 frontend tests (previous 60 plus 4).
- Existing 6 browser scenarios retained. Updated old title expectations and added workstation-aware preview assertion, Python syntax compiled. Playwright not run. Physical audible alarm not tested.
- Total expected CI count: 235 (165 backend + 64 frontend + 6 browser), not a verified CI result.

## Deployment and next steps

Apply update-only archive to clean main-based branch; run all three CI workflows. Existing migration head `0007_execution_finish` is unchanged. No new SQL grants or migration needed. Keep both Supabase projects and existing data. The Mumbai database was initialized and runtime connection verified by the user, but the application has not been connected to it yet. Existing authentication is intentionally unchanged in this increment, so the empty Mumbai project is not ready for an operator login. Do not add authentication users merely to repeat the prior provisioning process. Do not deploy this candidate until CI and operational tests pass.

Remaining Phase 3I: explicit trusted-local pilot access (no public identity bypass; retain normal authenticated mode), automatic session create/retrieve and enrollment under that mode, streamlined workspace/preferences, bulk copy of the 13 tracker fields, actual end-to-end latency measurements and physical alarm testing. A local name selector does not prove identity; it must not be exposed as a public operator authentication mechanism. Data policy approval remains required for actual work recordings. No Google Sheets writes.
