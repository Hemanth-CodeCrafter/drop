# Phase 3I-E — Three-material combinations

## Baseline and scope

Built from `DROP_Phase3I_D_complete.zip` with `DROP_Phase3I_D_CI_fix.zip` applied to `backend/tests/test_postgres.py`. User reported all Phase 3I-D CI checks clear. The current live Git branch was not independently verified. This update assumes Phase 3I-D including its test correction is already merged; apply to a fresh branch from that version.

Adds the **Three-item combinations** option to task generation. Select an operation, optional object category and workstation, and enter one material per line. The existing server-side combination generator uses unordered distinct materials (`n choose 3`); e.g. five unique materials produce ten tasks. Reordered/case-normalized inputs are duplicates for the same operator and scope. Separate operators may generate the same combination under Phase 3I-D's rules. Pair, single and role-based patterns are retained. The new pattern uses the existing `group` pattern with `group_size=3` in the API and database, not a new persisted enum.

## Compatibility and invariants

- Legacy custom group requests without a size remain pairs, including their preset codes and request fingerprints. Explicit `group_size=2` on a group request is canonicalized to the legacy payload. Triples have their own preset identity and are saved with `group_size=3`; loading a preset restores the group size. Existing saved groups of other sizes can still be used unchanged; creating new custom groups is restricted to sizes 2 or 3.
- The database already permits group sizes >=2, so **no new migration or grants are required**. The expected Alembic revision is still `0008_shift_handover`. If the Mumbai database is still at 0007, back it up, stop the application and follow the Phase 3I-D upgrade procedure before running this release. Do not downgrade or apply an upgrade against the wrong database.
- Current-batch isolation, normalized material signatures, operator scope, workspace/equipment boundaries, idempotency, title formatting, delete/regenerate behavior, completion-only ID assignment and existing tracker export remain in effect. No automatic Sheets writes.
- Existing server limit of 500 candidate tasks per batch and 30 material lines applies. A triple batch can contain at most 15 distinct materials (455 combinations); 16 generate 560 and are rejected even if some would be duplicates. For larger sets, overlapping batches can be intentionally supplied and duplicates skipped; simply splitting disjoint groups does not cover all cross-group triples. The server remains authoritative on normalization and counts.

## Verification

- Backend `python -m pytest -q`: **111 passed, 78 skipped** (no disposable PostgreSQL configured). Includes new pure tests and unchanged Phase 3I-D CI corrections. One new PostgreSQL scenario covers stored presets, pair/triple coexistence, operator scope, idempotency, deletion/regeneration and completion numbering, but it was not executed locally.
- Standalone TypeScript strict compilation of generation utilities/types passed; 10 standalone Node assertions covering three-material requests, legacy pairs, normalized minimum and saved presets passed. Syntax/transpile checks passed for the modified React screen and frontend tests.
- All six Playwright scenarios collected; one existing scenario extended to exercise triple generation, reordered duplicates and saved preset selection. Browser execution not performed locally.
- `npm install --offline` failed because @supabase/supabase-js is not cached. Full frontend build, Vitest and browser execution remain for CI.
- Expected CI totals (not verified): 189 backend, 86 frontend, 6 browser = 281 tests. Existing test cases retained, no files deleted.
