# Phase 3B — frontend foundation candidate

Baseline: Phase 2.2 full archive, user-reported GitHub Actions 87 passed (not independently rerun against PostgreSQL here). Backend files unchanged. No new database migration.

## Included
- React 19, TypeScript, Vite, Tailwind 3, React Router 7, TanStack Query 5 and Supabase JS 2. Version ranges allow compatible patches; registry unavailable, so no package-lock yet. CI uses npm install; commit generated lockfile after first successful install and switch CI to npm ci.
- Responsive protected shell, provisioned-email login using existing Supabase Auth, profile gate via `/me`, user-scoped query keys and cache clear on identity change, local sign-out.
- Typed read-only API client with bearer token, cancellation, no-store, and structured HTTP errors. Types are handwritten subsets of actual Phase 2.2 endpoints, not runtime validation or generated OpenAPI.
- Read-only session list (50 per page), gripper selection, allocation-filtered task list (50 per page), separate-tab task detail, running-attempt shortcut. No global totals inferred from paginated data. Historical title snapshots retained.
- No public signup, fake login, direct database client, command mutations, timer, generation form, role administration or reporting. These belong to later phases. Operator-ID sign-in mapping not implemented: current Supabase contract uses provisioned email/password until business policy and secure provisioning mapping are finalized.

## Verification
- Backend local: 57 passed, 30 skipped, 2.20s, PostgreSQL URL absent. User previously verified 87/87 on GitHub for same baseline archive.
- Dependency-free TypeScript modules typechecked with system tsc. Nine source modules syntax-transpiled. Nine separate Node assertion scenarios executed for titles, config, authorization header, missing token, path/filter, and error mapping. These are not Vitest execution.
- Nine Vitest tests supplied; not run here. npm registry DNS failure prevented dependency installation; full TSX typecheck, Vite build, browser rendering, live Supabase and end-to-end validation remain unverified. CI checks install/typecheck/test/build. No lockfile manufactured.

## Open risks / later work
- Validate exact GitHub baseline before overlaying. No direct push performed.
- Test Supabase with asymmetric JWT keys and active DROP user mapping; no production credentials in repository. Use only publishable/anon public key. Config checks are defensive, not authorization.
- Hosted SPA requires route fallback to index.html. Set exact backend CORS origin. Live authorization remains backend-owned; cached read state is not proof of current permission.
- Finalize operator login policy, physical equipment assignment and running-gripper restrictions. Add typed mutation contracts with stable idempotency keys when workflows are implemented. Add session summary/filter APIs before dashboard totals. Verify accessibility with actual browser.
