# DROP changelog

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
