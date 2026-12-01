> **Phase 3E.1 plan update:** use latest merged 3E source, implement flexible workspace and equipment assignment before execution UI. CI acceptance target is 141 backend + 42 frontend tests, full TypeScript and Vite build; no production readiness claim.

> **Phase 2.3 plan update:** after Phase 3B merge, revise backend for provisional Pick, completion-only Task IDs, switching/abort notification, and equipment entry by operator/supervisor. Then Phase 3D dashboard/site management, 3E generation, 3F execution/notifications, 3G history; Phase 3C auth simplification postponed until before 3H integrated acceptance. 3D and later not yet implemented. See [PHASE23_REPORT.md](PHASE23_REPORT.md).

> **Phase 2.2 precedence:** the earlier session-wide prefix/counter and duplicate scope are superseded by the approved session-scoped gripper allocation identity and per-allocation sequence. See [PHASE22_REPORT.md](PHASE22_REPORT.md) for the current business decisions, schema/API changes, migration policy and unresolved items. The remainder of this document preserves earlier planning context.

> Historical foundation plan. Current status and tests are in `PHASE21_REPORT.md` and `TEST_RESULTS.txt`; old milestones and counts below are not current.

# DROP: engineering plan (first deliverable)

## 1. Repository
```
drop/
  backend/  app/{api,application,domain,infrastructure}  alembic/  tests/{unit,integration,api}
  frontend/ src/{app,features,api,lib}  e2e/
  docs/  .github/workflows/  docker-compose.yml  .env.example
```
## 2. Backend
Layers: router → application command (one transaction) → pure domain → repository → PostgreSQL. Modules: identity, catalogue, sessions, generation, execution (tasks+attempts), reporting, audit. Synchronous SQLAlchemy 2, Pydantic v2, Alembic. **Done:** `domain/` (generation, signatures, titles, time slot, state machine) with 22 passing tests.
## 3. Frontend
Vite + React + TS, React Router, TanStack Query, Tailwind. API is the only source of truth; no optimistic updates for Start/Complete/Retake; idempotency key created on user intent and reused on retry; countdown computed from server time offset; active attempt restored from `/me`.
## 4. Database
UUID PKs, text+CHECK states, no cascades, partial unique indexes: one running attempt per task; duplicate key (session, environment, workstation, operation, signature) where status not in deleted/voided; unique (session, task_sequence). Insert-only audit_event and attempt_correction; app role has no DELETE on history.
## 5. Auth
Supabase Auth issues JWTs; FastAPI verifies signature, issuer, audience, expiry, and loads role/active flag from its own `app_user` table on every request. Admin-created accounts, no public signup.
## 6. API
Resources for reads, explicit commands for writes (`/tasks/{id}/start|retake|abort|void`, `/attempts/{id}/complete`, `/sessions/{id}/generation-previews|generation-batches`). One error shape `{code,message,fields,request_id}`.
## 7. Task ID allocation
Inside the Start transaction: lock session row, lock task row, `UPDATE work_session SET next_seq = next_seq + 1 RETURNING`, insert attempt + audit + idempotency record, commit. No sequences, no MAX+1.
## 8. Migrations
Alembic, expand-then-contract, separate migration/app DB roles, CI upgrade test from empty and previous release.
## 9. Testing
Unit (done for domain) → real-PostgreSQL integration (separate connections, forced overlap) → API → Vitest → few Playwright journeys. The seven mandatory concurrency tests run only against PostgreSQL.
## 10. CI/CD
GitHub Actions: lint, types, backend tests with Postgres service, frontend tests, build, OpenAPI→TS drift check, deploy.
## 11. Deployment
Pilot: Cloudflare static + Render Free + Supabase Free (Singapore), Data API off, off-site encrypted nightly dumps. Free tiers are pilot-only (sleep, pause, no backups).
## 12. Milestones
Follow master prompt phases 1-12; Phase 3 onward is blocked on decisions #1, #2, #5 and #19 (site scope).

## Phase 3E revised milestone
Combine dashboard preview/confirmation with dynamic operation names, independently selected material patterns, named roles and optional title templates. Continue using the existing server generation engine, session-level duplicate serialization and completion-based numbering. Next: Phase 3F execution UI, Phase 3G history, deferred 3C authentication, 3H end-to-end checks. See current phase reports for superseding lifecycle decisions.

## Phase 3E.1 milestone
Add session-scoped free-text workspace registration, separate equipment/prefix inputs, previous site configuration suggestions, stale-safe audited corrections and migration-level prefix protection. Preserve the original generation endpoints and all prior tests. Verify with real PostgreSQL and full frontend CI before merge. Then Phase 3F connects Pick/Start/Complete/Leave/Retake, server-authoritative timers, separate tabs and switch notifications; Phase 3G history/reporting handoff; deferred 3C authentication before 3H end-to-end pilot acceptance.

## Phase 3F candidate
Execution page, custom countdown, Finish/Confirm, editable measurements, abort and retake, cross-equipment repeat and recovery implemented. CI target 200 tests; full frontend and PostgreSQL verification pending. Next 3G history, deferred 3C auth, 3H browser integration, Phase 4 reporting and Phase 5 pilot.

## Phase 3G candidate
Implement scoped, paginated task history and full attempt details, captured-minute/cycle correction with expected old values and append-only audit, supervisor/admin abandoned selection recovery using existing execution lock. Enforce supervisor session assignment across legacy session-bound APIs; provision existing authorized supervisor memberships as part of rollout, automatically assign creator only for truly new session. No schema migration; reapply runtime grants. Preserve previous 200 regression cases, target 222 (162 backend, 60 frontend). Local PostgreSQL/frontend dependencies not available; fresh CI and browser-level validation required. Next: deferred 3C simplified authentication, 3H end-to-end browser and live Supabase checks, Phase 4 productivity reporting/exports, Phase 5 pilot. No cross-session retake feature.

## Phase 3H candidate (current plan supersedes earlier phase ordering)
Per user direction proceed to browser integration now using existing provisioned
Supabase email/password login; Phase 3C remains deferred. Six isolated browser
journeys against the built UI, real FastAPI and restricted PostgreSQL role have
been added in a dedicated workflow, with synthetic external authentication only.
Acceptance: original 162 backend and 60 frontend cases, full typecheck/build,
plus all six browser journeys. Actual Supabase authentication and device-level
alarm/lock-screen checks remain separate. Next: Phase 4 reporting/exports, Phase
5 deployment/pilot; finish deferred authentication before operational rollout.
See `PHASE3H_REPORT.md` and `../e2e/README.md`.
