# Phase 3I-D — Shift handover

CI candidate based on Phase 3I-C complete archive. Starting number is optional on new equipment allocations only (1–999999); existing allocations keep their counters. Manually enter the previous shift's last successful ID + 1. No cross-session counter reservation. Duplicate scope includes immutable generation-batch requester, not actual performer; execution and productivity still use actual performer. Individual and page-scoped bulk soft deletion (up to 50) of unselected pending or aborted/incomplete tasks without permanent IDs, retaining attempts. Completed tasks cannot be deleted. Bulk deletion is all-or-nothing.

## Deployment after CI passes
1. Backup Mumbai database; finish or abort active recordings and release all task selections. Stop backend and other writers.
2. Using the Mumbai administrative connection in MIGRATION_DATABASE_URL (not runtime), run `python -m alembic upgrade head` from backend and verify `python -m alembic current` reports `0008_shift_handover (head)`. Migration backfills generator identity and changes uniqueness; it intentionally refuses to run with active selections or attempts. No downgrade supported; restore verified backup if necessary.
3. Restart backend using the restricted runtime connection and existing local pilot settings. Restart frontend. No new grants expected; existing table-level SELECT/INSERT grants cover the added field.
4. Test synthetic handover from B-25, two operators generating the same task, repeat within the same operator blocked, deletion and regeneration, and completed task protection. Do not paste test data into live tracker.

## Verification
Local backend: 101 passed, 77 skipped (PostgreSQL not available). Changed frontend files passed TypeScript transpilation syntax checks, not a full build or Vitest. Expected CI collection: backend 178, frontend 83, E2E 6 (267 total). Full migration and browser verification pending. No live database changes made.
