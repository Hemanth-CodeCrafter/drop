# Phase 2.1 — Backend hardening report

## Basis and scope

Continued `DROP_Phase2_candidate.zip`, not a rewrite. The user supplied a GitHub Actions log for that baseline: 47 passed, 2 warnings in 1.67 s, including the six PostgreSQL tests. That log is user-reported verification; this environment did not independently retrieve the GitHub run. The new candidate does not change the approved Task/Attempt, session identity, current-batch-only, Task ID, retake, or material naming rules. No frontend, workbook migration, production deployment, new operational workflow or material master was introduced.

## Findings and changes

| Finding in Phase 2 | Phase 2.1 change |
|---|---|
| Cached idempotent response bypassed current action authorization | Check current active state/role, then recheck action permission and assignment or original performer on replay. Preserve the original response and do not execute the state transition again. |
| Reused runtime roles could retain excessive direct privileges | Revoke direct schema/table grants and apply a narrow allow-list. UPDATE is restricted to columns used by commands; immutable title/signature/context fields cannot be updated by the runtime role. Inherited roles/ownership remain a deployment concern. |
| Task and generation batch contexts could diverge on direct database writes | New revision `0002_batch_integrity` checks existing records, validates task context including nullable workstation equality, and prevents changes to batch context. Revision 0001 is byte-for-byte unchanged. |
| GET task detail used separate reads without synchronizing with writers | Take a shared session lock for a consistent task/attempt/material/device view against normal commands. |
| Device data stored at Complete was absent from detail and audit | Attach optional device data to attempt detail; append a separate device audit event in the same transaction. |
| JWT lookup did not prefilter unsupported signing headers and treated JWKS outage as invalid credentials | Restrict algorithms to RS256/ES256, require key ID, check key/algorithm agreement, cap token length, verify signature/issuer/audience/expiry/UUID subject, and distinguish key service outage (503) from invalid credentials (401). |
| Invalid Unicode may reach PostgreSQL or be echoed by validation errors | Reject NUL and surrogate code points recursively in inputs; return sanitized validation details without echoing arbitrary input. |
| Minute-sampled shift overlap check could miss short overlaps | Exact half-open interval overlap detection, including overnight boundaries. Shift definitions remain configurable. |
| Empty title templates accepted | Reject empty generated titles. |
| Two test-run deprecation warnings | Add Alembic `path_separator=os`. Use HTTPX ASGITransport directly in tests rather than deprecated Starlette TestClient HTTPX integration; no dependency upgrade to untested HTTPX2 required. |
| Old planning documents contained contradictory historical statements | Clearly mark old schema/plan/report as historical and update stale Retake and prefix wording in the decision register. |

## Verification performed here

- Re-executed original candidate: 41 passed, 6 skipped locally (the user independently reported 47 passing on GitHub).
- Updated suite: 75 collected; 54 passed, 21 PostgreSQL tests skipped; no warnings or failures in final local run. See `TEST_RESULTS.txt`.
- Local JWT tests use genuine RSA signing/verification with locally generated keys, but substitute the JWKS lookup. They cover valid claims, invalid issuer/audience/expiry/UUID, invalid signature, unsupported algorithm and JWKS connection failure. No live Supabase project was accessed.
- Python compilation completed. Offline SQL generated for full upgrade, incremental upgrade 0001 to 0002, and 0002 downgrade. Offline rendering does not validate execution against PostgreSQL.
- The six existing PostgreSQL tests plus 15 new ones cover same/different-task starts, duplicate generation, rollback, retake/abort, delete/start, complete/abort, close/start, concurrent retakes, cross-session performer uniqueness, concurrent retries, revoked assignment/role, actual restricted-role commands and privilege checks, signed-token authenticated API flow with substituted JWKS, migration preservation, direct duplicate/timing/context constraints and pending deletion/regeneration. **These 21 tests were not executed here.**
- CI now requires a configured PostgreSQL URL via `DROP_REQUIRE_POSTGRES=1` and shows skipped test details. Dedicated PostgreSQL 16 service provides the disposable cluster. Tests include role creation, so do not run against production or a shared operational cluster.

## Decisions and limitations

- The new migration is additive and preserves history; it intentionally aborts if old tasks disagree with their generation batch. It should be applied in a maintenance window to a verified staging copy first. Existing migration files are unchanged. Runtime grants must be reapplied after upgrading an actual installation.
- Column-level privileges constrain direct changes to identity, title, signature and context but cannot enforce every legal state transition or append-only semantics for mutable task/attempt fields. The backend service remains the only supported writer. Database signature/material cross-row equality is still verified by the write path, not a trigger.
- Permission replay checks are against current observed database state. They do not guarantee cancellation of an already in-flight authorized transaction, nor implement a general Supabase session/token revocation service.
- Real Supabase JWT key discovery/rotation, actual deployment role memberships, schema exposure, TLS, backup restore, rate limits and production security review are not verified. The current CI role test runs in a disposable cluster, not the managed Supabase project.
- Existing provisional rules remain provisional: one operation per batch, session ownership/assignment detail, prepared retake on session closure, prefix meaning, allocated duration timing, captured minutes semantics, cycles, void/regeneration, corrections/invalidation and issue handling. No new approvals are inferred. User/assignment provisioning is still administrative SQL, not a finished management workflow.

## Next gate

Create `phase-2.1-hardening` from the passing `main`, apply the update and push. Expect 75 passing tests, zero failures and zero skips; this target is not an achieved result. Review the CI log before merging. A green run establishes the automated hardening gate, not production readiness. Verify live Supabase separately before pilot; keep frontend development separate until the backend review gate is accepted.
