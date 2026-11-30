> **Phase 2.3 update:** this remains the read-only Phase 3B shell. The API client now supports explicit Pick, Start with current selection token, and Leave. No links automatically pick or abort tasks yet; dashboard and execution controls follow in 3D–3F. Existing authentication remains, operator login simplification postponed. See `../docs/PHASE23_REPORT.md`.

# DROP frontend — Phase 3E.1 candidate

Node 22 and npm. From `frontend/`:

```sh
npm install
cp .env.example .env.local
# Edit .env.local: backend origin, Supabase project URL and public anon/publishable key.
npm run dev
```

Windows: use `Copy-Item .env.example .env.local` in PowerShell. Never use service-role keys, database passwords or JWT signing secrets in VITE variables. Start backend using root README. Set `DROP_CORS_ORIGINS=http://localhost:5173`. Provision a Supabase user and matching DROP profile/session assignment using the backend's existing process. No signup or fake identity. Current login uses provisioned email/password; operator ID login is not yet implemented. If environment configuration is missing, a setup notice appears rather than a fake dashboard.

Open http://localhost:5173. Session dashboard, separate physical equipment/prefix entry, saved equipment suggestions, audited equipment correction, task list, free-text environment/workstation and operation generation, and read-only task details are available after authentication. New workspace names are saved when preview is requested; tasks are created only on confirmation. Start/Complete/Retake UI will be added in Phase 3F. Use the backend at revision 0006 with current runtime grants.

```sh
npm run typecheck
npm test
npm run build
npm run preview
```

Build output: `dist/`. For future deployment configure SPA fallback for `/tasks/:tid`, exact CORS origins, HTTPS, and public environment variables at build time. Vite preview defaults to port 4173, so add that origin explicitly for authenticated preview if needed. First CI installation generates a lockfile; create/commit it from trusted install and use npm ci thereafter. Full dependency installation and browser checks were blocked locally by network DNS. See `../docs/PHASE3B_REPORT.md`.
