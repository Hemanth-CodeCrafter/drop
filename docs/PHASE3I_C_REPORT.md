# Phase 3I-C — manual UMI tracker export and equipment recall

Baseline: supplied Phase 3I-B complete archive, user-reported CI 177 backend + 69 frontend + 6 browser tests. Direct git access failed DNS; public repository web view was stale (Phase 3G README). Compare update against merged 3I-B before committing. No backend logic, migrations, grants or auth changes.

## Manual tracker export

History → filter to one working date/site/shift → select up to 50 eligible completed tasks on this page → Prepare tracker copy → inspect 13-column preview → Copy rows to clipboard → paste at column A of the next empty row in the appropriate recording tab. Use the manual TSV textarea if clipboard permission fails. Test in a disposable sheet first. No headers are copied. No live sheet reads/writes or Google credentials are involved.

Columns A:M: Date (DD/MM/YYYY, working date even for overnight shifts), Task id (permanent ID), Time Slot (server's existing first-start IST hour label), Name (effective performer), Environment ID, Task type (descriptive title body without separate task ID), Items used (materials in stored order, comma-separated), Total Time Captured (effective captured minutes), No.of cycles per task (effective cycles), UMI Left No, UMI Right No, SD Card No (comma-separated), Trinet No. Equipment comes exclusively from the effective attempt snapshot, never current allocation. Optional SD/Trinet stay blank; missing required fields or missing historical snapshot stop the whole preview. Numeric measures retain fractional minutes and integer cycles. Text delimiters/control characters are replaced with spaces; spreadsheet-literal escaping applied to formula-like or ambiguous identifier strings. Verify actual Sheets paste behavior, date recognition, and any identifiers with leading zeros in a disposable copy before live use.

The export uses existing authorized history detail reads, at most four concurrently; no additional backend access. Mixed sessions blocked. Only status completed with a visible valid effective attempt is eligible; no active retakes, incomplete, void or deleted records. If a history performer filter matched an older attempt but not the effective one, preparation stops. Rows sorted by first Start timestamp. Preview is a point-in-time read, not an atomic multi-record transaction; refresh after changes, prepare again before copying. No auto-export, no sync, no durable row identity in Sheets.

Browser-local advisory markers record successful clipboard button copies by task UUID (last 2,000 per operator); never confirm a paste. Default bulk select skips marked tasks; manual reselection allows recovery/correction with a confirmation. Manual textarea copies, other browsers/devices and cleared storage are not tracked. Existing rows must be checked manually; update in place after retakes or corrections. No claim of exactly-once delivery. The marker stores no measurements or text. Keep this local-pilot browser trusted.

## Equipment recall

Opt in when saving equipment; browser stores physical identifiers only per operator/site. Explicitly load remembered values, review, enter a new session prefix, and save through existing server validations. Forget button clears that site's local saved configuration. Never stores previous prefix, counter or allocation ID. Existing site equipment suggestions remain available. No automatic allocation or identity reuse. Browser storage failure does not block recording.

## Rollout

1. Merge Phase 3I-B first; branch from current main, apply update-only archive. Review diff and run all CI workflows. No SQL change for 3I-C itself.
2. After CI, use Phase 3I-B report for Mumbai setup: run `backend/scripts/local_pilot_grants.sql` as migration admin in Mumbai once, not in Sydney. Existing revision 0007 and runtime_grants.sql already applied. Use Mumbai drop_runtime DATABASE_URL, never postgres. Set DROP_LOCAL_PILOT=1 and DROP_CORS_ORIGINS=http://127.0.0.1:5173. Start backend with `--host 127.0.0.1 --port 8000 --no-proxy-headers`. Frontend .env.local: VITE_DROP_LOCAL_PILOT=1 and VITE_API_URL=http://127.0.0.1:8000. Start Vite with `--host 127.0.0.1 --port 5173 --strictPort`. Use exact 127.0.0.1 origin. Keep password-free mode localhost only; no public deployment. Use only synthetic data until authorized.
3. Add pilot operator, configure actual shift, test equipment recall, generate titles, alarm, start/finish/confirm, retake/correction, then prepare and paste synthetic rows into a disposable tracker tab. Verify times, dates, numeric measures, column order, formula escaping, duplicate warnings and actual responsiveness. Keep Sydney intact.

## Verification

Backend local pytest 101 passed / 76 skipped (PostgreSQL unavailable). 13 new Vitest cases authored; full npm install/build/Vitest and browser execution blocked by unavailable dependencies. Six existing E2E journeys collected; extended two with assertions for equipment recall and clipboard/corrected history. Standalone TypeScript utility checks and Node assertions described in TEST_RESULTS.txt. Expected CI 177 backend + 82 frontend + 6 E2E = 265, not verified here. No tests deleted.
