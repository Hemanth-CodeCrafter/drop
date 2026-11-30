# DROP Phase 2.1 — update manifest

Base: `DROP_Phase2_candidate.zip` (user-reported 47 passing tests).
Base archive SHA-256: `f2b293a39bef0fd9e4544c7d10c7425bc1c2b6a7b63bb170b593ba6b4400af29`.

Apply the update-only archive over a clean local clone of that baseline on a separate `phase-2.1-hardening` branch. Copy the contents inside `drop/` into the repository root. Do not replace the repository folder itself or touch `.git`. If you changed any of these files yourself, inspect conflicts before replacing. No files are removed. Full archive also supplied.

## Modified (16)
- `.github/workflows/backend.yml`
- `README.md`
- `backend/alembic.ini`
- `backend/app/domain/generation.py`
- `backend/app/domain/policy.py`
- `backend/app/domain/shifts.py`
- `backend/app/main.py`
- `backend/app/services.py`
- `backend/scripts/runtime_grants.sql`
- `backend/tests/test_phase2.py`
- `backend/tests/test_postgres.py`
- `docs/DECISIONS.md`
- `docs/ENGINEERING_PLAN.md`
- `docs/PHASE2_REPORT.md`
- `docs/SCHEMA.md`
- `docs/TEST_RESULTS.txt`

## Added (7)
- `CHANGELOG.md`
- `backend/migrations/versions/0002_batch_integrity.py`
- `backend/tests/__init__.py`
- `backend/tests/conftest.py`
- `backend/tests/http_client.py`
- `docs/PHASE21_REPORT.md`
- `docs/phase21_upgrade.sql`

## Removed (0)

None.

## Verification

GitHub Actions should run all 75 tests; 54 passed locally and 21 PostgreSQL tests were skipped. See `docs/PHASE21_REPORT.md`. Do not merge until CI passes and its output has been reviewed. No deployment or live migration is required to run CI.
