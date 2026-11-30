# Phase 2 implementation report (historical baseline)

> Subsequent user-reported GitHub Actions output: 47 passed, 2 warnings, 1.67s. For the next candidate and its distinct verification status, see `PHASE21_REPORT.md`.

## Scope and precedence
Continued the original ZIP. Later consolidated decisions override the older Architecture Review. The existing domain test suite was run before modifications (34 passed). No workbook records or production data were imported.

## Delivered
- Domain fixes: shared Start transition including retry after abort; no Cancel Retake; canonical JSON signatures; pre-enumeration combination caps and bounded role candidate expansion; material and title-template validation.
- SQLAlchemy 2 metadata and imperative ORM mappings for 18 tables; Core repositories/services for explicit transactional queries. No Material Master. PostgreSQL 15+ partial unique indexes, NULLS NOT DISTINCT, checks, UUID keys and no cascading delete.
- Frozen initial Alembic migration (offline SQL generation verified), separate runtime-grant script, local Compose configuration and CI workflow.
- Session commands, generation preview/commit, task reads, Start, Retake, Complete, Abort, Delete and Void; session locks and idempotency advisory locks; audit writes in the same transaction. JWT verification and active DROP-user lookup, role enforcement, error mapping, OpenAPI.
- Regression tests, static DDL checks, HTTP smoke tests and a real PostgreSQL integration suite.

## Deliberate decisions requiring review
- Voided tasks retain duplicate protection until an intentional regeneration policy is approved. Deleted pending tasks release it. This differs from older schema draft's void exclusion.
- Start after Incomplete creates a new attempt immediately using normal Start; Start on retake_ready activates its existing not_started attempt. No permanent cancel workflow. Closing with a prepared retake is currently permitted, with reopening needed to start it.
- Existing provisional role policies for generation, retake, pending deletion, close and catalogue administration remain provisional. Session opening uses supervisor/admin policy. Assignment and catalogue provisioning are manual; no management endpoints yet. Do not treat these as final permissions.
- New-attempt allocation supplied at Start; prepared retake uses previous allocation unless overridden at Retake. Cycles/captured duration/device metadata optional at Complete. No quality acceptance workflow. Correction storage exists but correction/invalidation commands and issue tables are deferred.
- Prefix defaults to A and is configurable when opening a session. Shift list is not seeded except explicitly labeled demo examples.
- Generation API currently accepts one operation per batch, matching existing domain and draft schema; multi-operation atomic batch support remains pending. Candidate expansion cap 10,000, task cap 500, material names max 200 chars; SHA-256 index key avoids oversized PostgreSQL index entries (canonical signature also stored).
- Runtime grant script must be applied by deployment administrator; not automatically applied in migration because the runtime login is environment-specific. Privilege verification is pending. Alembic downgrade deliberately refuses destructive schema removal.
- Schema and task state consistency rely partly on the single write path; cross-row validation of batch/task context and signature/material rows is not enforced by DB triggers. No rate limits, token revocation policy beyond active user checks, full role management, reporting or production hardening in this candidate.

## Verification
Baseline: 34 passed. Final results are recorded in TEST_RESULTS.txt. Live PostgreSQL tests are skipped without DROP_TEST_DATABASE_URL. Installation attempts for PostgreSQL and Psycopg were blocked by network/DNS access in the environment. Offline migration SQL and Python compilation are not substitutes for executing migration. Supabase JWT integration with a real project and runtime grants have not been exercised. CI configuration is supplied but not executed. Phase 2 remains a candidate until these gates are met.

## Next gate
Run PostgreSQL integration suite and migration with PostgreSQL 16; add direct constraint and permission checks under the restricted role, real authenticated API tests, session-close/delete/complete/abort races, cross-session performer collision, authorization and JWT edge cases. Resolve provisional business policies before pilot. Do not proceed to production on smoke tests alone.
