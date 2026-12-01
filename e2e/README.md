# DROP Phase 3H browser integration

Six Playwright/Chromium journeys exercise the **built React application, real
FastAPI HTTP routes and real PostgreSQL 16**, with the application connected as
`drop_runtime` using the existing `runtime_grants.sql`. No browser-to-database
access and no production authentication bypass are added. The only external
service simulated is Supabase Auth: test-only signed JWTs and an intercepted
synthetic identity-provider HTTP response. FastAPI still verifies JWT signature,
algorithm, issuer, audience, expiry, and DROP identity/authorization. The JWKS
retrieval is substituted only inside the isolated Python test process.

The normal backend and frontend workflows stay unchanged. A separate **DROP
browser integration** workflow runs on each push/PR and can be dispatched manually.
It creates its own PostgreSQL service, builds Vite with synthetic auth settings,
installs Chromium and runs the six journeys. Failure screenshots and traces are
uploaded for seven days (synthetic accounts/data only). No real Supabase key,
project, customer data or credentials should be used.

## Run locally (optional)

Use a fresh, isolated PostgreSQL cluster (not a local production database or a
port forwarded to a production database). For example, with Docker installed:

```sh
docker run --rm --name drop-e2e-db -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=drop_e2e -p 127.0.0.1:55432:5432 postgres:16
```

In another terminal in the repository root, wait for database readiness, then
install dependencies and prepare the application. These commands use bash:

```sh
python -m pip install -r backend/requirements-dev.txt -r e2e/requirements.txt
python -m playwright install chromium
npm --prefix frontend install --no-audit --no-fund
export VITE_API_URL=http://127.0.0.1:8001
export VITE_SUPABASE_URL=https://drop-e2e.invalid
export VITE_SUPABASE_ANON_KEY=sb_publishable_e2e_only_not_a_real_key
npm --prefix frontend run build
npm --prefix frontend run preview -- --host 127.0.0.1 --port 5173 --strictPort
```

In a third terminal, run the test suite:

```sh
export DROP_E2E_DATABASE_URL=postgresql+psycopg://test:test@127.0.0.1:55432/drop_e2e
cd backend
python -m pytest -q -ra ../e2e/browser_scenarios.py
```

For PowerShell, use `$env:VITE_API_URL = 'http://127.0.0.1:8001'` etc. instead
of `export`; the Python and npm commands remain the same. A compatible installed
Chromium can be selected by setting `DROP_E2E_CHROMIUM_PATH`, otherwise the
Playwright-managed Chromium is used. Stop the preview and disposable Docker
container afterward. Do not reuse the same database for a second run. The suite
refuses non-loopback hosts, other database names/users, an existing DROP schema
or an existing runtime role. It never drops a database or schema.

## Scope and acceptance

- Existing backend: 162 tests; existing Vitest: 60 tests. The new suite is
  explicitly invoked outside the existing backend test discovery, so these counts
  are not replaced. Six additional browser journeys are expected to pass.
- Missing dependencies/database/browser are failures in the dedicated workflow,
  not successful skips. A local `--collect-only` or isolated browser smoke is
  not equivalent to running the journeys.
- Synthetic auth checks sign-in, sign-out, invalid/expired/forged JWTs and user
  scope. Actual Supabase provisioned login, refresh and sign-out require a
  non-production project and explicit verification later.
- Visual timer expiry is asserted, not physical alarm volume, notification
  permissions, mobile OS lock-screen/background scheduling or hardware capture.
- No production runtime source, migrations, privileges or existing tests are
  modified by this release. If a browser journey finds a defect, diagnose and
  repair the actual app rather than weakening its assertion to obtain green CI.
