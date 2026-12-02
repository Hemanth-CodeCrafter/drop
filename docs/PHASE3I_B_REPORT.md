# Phase 3I-B — trusted local operator pilot (CI candidate)

Base: Phase 3I-A complete archive. Normal Supabase authentication remains the default.
The optional pilot trusts anyone with access to the local computer: profile selection is
not authentication. Do not use on a public server, LAN, tunnel, reverse proxy or shared
production database. Use a dedicated approved pilot database and synthetic data until
company approval. Pilot profiles can create catalogue entries and open/join sessions;
other privileged actions remain protected. Site and shift are remembered per profile;
physical equipment suggestions remain available, not automatic prefix reuse.

## Setup after CI passes

1. Stop existing frontend/backend. Use the Mumbai project, with migration 0007 and
   runtime_grants.sql already applied. As migration administrator in its SQL editor,
   run the entire `backend/scripts/local_pilot_grants.sql` once. This grants a narrow
   SECURITY DEFINER provisioning function, not direct app_user INSERT.
2. In backend PowerShell set DATABASE_URL to the Mumbai **drop_runtime** URI securely
   as before (not postgres); verify current_user. Set:

```powershell
$env:DROP_LOCAL_PILOT = '1'
$env:DROP_CORS_ORIGINS = 'http://127.0.0.1:5173'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

3. In frontend, back up existing .env.local outside the repository. Replace its
   contents with the following two lines (no Supabase key required in pilot mode):

```dotenv
VITE_DROP_LOCAL_PILOT=1
VITE_API_URL=http://127.0.0.1:8000
```

4. From frontend run `npm.cmd install` if dependencies are missing, then
   `npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort`. Open
   http://127.0.0.1:5173/ (not localhost). Add your operator name once, configure
   site and shift if missing, select date/shift, then Continue to equipment.
   The action opens/retrieves a session and self-enrolls the selected pilot profile.
5. Test with synthetic equipment and tasks. Check alarm, title, start/finish,
   history, retake, operator switching and measured responsiveness. No sheet writes.

## Disable

Stop both servers; unset DROP_LOCAL_PILOT, restore normal frontend env and Supabase
configuration; run `backend/scripts/disable_local_pilot.sql` as administrator to
remove optional provisioning function. Existing recordings and profiles remain.
Pilot profiles are separate from authenticated accounts; no identity migration.

## Verification

Local backend pytest: 101 passed, 76 skipped (PostgreSQL unavailable). Full PostgreSQL,
frontend build/Vitest, existing Playwright tests and local pilot UI operational tests
remain required. Expected counts if all run: 177 backend, 69 frontend, 6 existing E2E.
No new Alembic revision. Bulk copy is deferred.
