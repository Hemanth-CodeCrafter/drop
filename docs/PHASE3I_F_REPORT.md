# Phase 3I-F — Repeated material combinations

## Baseline

Exact user-uploaded `drop-main (9).zip`, GitHub archive commit `5d64c8737f86e754d775f65d5759f61983ce0e43`. No older candidate archive used. Apply to a new branch from that merged version. No source files removed.

## Behavior

- Select Two-item or Three-item combinations and check **Allow repeated materials**. The checkbox defaults to off for new patterns, and saved presets restore the flag. Existing individual, distinct-group and role-based patterns are unchanged. Materials remain arbitrary free text, one name per line; object category, custom title template and workstation behave as before. Repetition assumes adequate physical quantities; DROP does not track stock counts.
- For n unique normalized names, repeated pair/triple counts are C(n+1,2) and C(n+2,3). With two names, triples produce four tasks; with four, twenty. Order is irrelevant. The existing 500-candidate batch and 30-input-line limits apply: repeated triples allow up to 13 unique names (455 candidates), 14 exceed the limit (560); pairs allow up to 30 (465). Inputs with duplicate spellings are still collapsed.
- Signature format is unchanged: the normalized sorted list retains multiplicity. A distinct combination generated with repetition on/off shares its signature and is blocked in the same operator/workspace scope. Different quantities or operators may produce new tasks. Existing distinct titles retain their wording; repeated tasks use explicit counts for each material (e.g. `2 × OREO AND 1 × BOURBON`). Saved preset identity includes repetition only when enabled; old API fingerprints/preset codes are unchanged. No permanent IDs assigned during generation.
- Existing material uniqueness remains: a repeated material is represented by a single material snapshot row with `quantity` from 1 to 3. Role material quantities remain 1. Cross-gripper copies preserve quantity and signature. Manual 13-column tracker export includes explicit quantities in Items used when any quantity exceeds 1. No automatic sheet writes.

## Database upgrade

**New migration required:** `0009_material_repetition` (previous head `0008_shift_handover`). This adds `drop.operation.allow_repeated_materials` default false and `drop.task_material.quantity` default 1, both NOT NULL with check constraints. No old data rows, signatures or IDs are removed or renamed. No automatic downgrade is provided because it would lose quantities. Existing runtime table-level SELECT/INSERT grants cover the added columns; no privilege expansion or new grant script is needed. Do not use administrator credentials to start the backend.

After CI passes and merge is complete: finish/abort recordings, release selections, stop application writers, create and verify a fresh private Mumbai application-schema backup (both `drop` and `public` schemas, without `--table` filters), confirm migration URL points to Mumbai and current revision is 0008, run `alembic upgrade head` as migration owner, confirm 0009 and verify old quantities default to 1, then restart using restricted runtime and existing local pilot settings. Verify quantity-aware generation, completion, retakes, and tracker paste on synthetic data. Do not restore over the live database merely to test a backup. No live migration performed by this package.

## Verification

- Backend local: 120 passed, 79 skipped (disposable PostgreSQL unavailable). Expected 199 in full CI. Added nine pure test cases and one PostgreSQL scenario; migration preservation fixture now reflects the pre-migration operation table and checks old material quantity. Existing assertions retained except expected migration head.
- Offline migration SQL generation for 0008 -> 0009 and Alembic heads passed; actual PostgreSQL execution not verified locally.
- Standalone strict TypeScript compilation for generation/export helpers, nine Node assertions, TSX/test syntax checks passed. Four new Vitest cases; expected 90 frontend tests. Full npm install/build/Vitest blocked by missing cached Supabase dependency.
- All six browser tests collected; existing generation scenario extended for checkbox, quantity titles, distinct overlap and saved preset. Browser execution pending CI.
- Expected total 295 automated tests (199 backend + 90 frontend + 6 E2E), not a verified CI result.
