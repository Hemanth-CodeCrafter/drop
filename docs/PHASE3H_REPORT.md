# Phase 3H — browser integration candidate

Baseline: uploaded merged Phase 3G main commit
`b23d0c4d6c8c1f6e6f0d80d890e968258beec6d3`, user-confirmed 222-test baseline
(162 backend / 60 frontend). Phase 3C remains postponed by user direction; use
the existing provisioned email/password login. No new auth or assignment UI.

## Delivered

- `.github/workflows/e2e.yml`: isolated PostgreSQL 16, built Vite app, real
  FastAPI, headless Chromium, test-only signed tokens and synthetic auth HTTP
  service. The API uses the actual restricted runtime database role. No fake
  business endpoints or test-mode production authentication code.
- `e2e/browser_scenarios.py`: six explicit pytest browser journeys.
- `e2e/README.md`: safe local reproduction instructions, limits and acceptance.
- Failure-only screenshots and Playwright traces for diagnosis. Synthetic data
  only; do not use production credentials or attach traces from real accounts.

## Journey coverage (written, pending integrated CI execution)

| Journey | Browser actions and real API assertions |
|---|---|
| Login and authorization | Incorrect password then sign-in, session access, sign-out/reload, missing/invalid/expired/forged token rejection, inactive accounts, operator catalogue restriction, supervisor scope |
| Dynamic generation | Register equipment, free-text workspace, current-batch pair counts 3/1/6, reverse pair and normalized name duplicates, different operation/workstation, single-material and named-role generation, task preview has no task creation, permanent IDs absent |
| Finish, confirmation, recovery and retake | Actual separate tab; timer 4:20, server-authored Start and Finish; transient browser offline/online, reload running and awaiting confirmation; defaults 8 and 4; finish timestamp unchanged after confirmation; retake 3:45 => 3.5, same ID, effective attempt; cross-equipment repeat 3:25 => 3, separate sequence |
| Automatic/manual abort and expiry | Switch running task and switch after Finish, reuse provisional ID, old tab loses control, timer expiry does not complete, cancel/confirm manual abort, stale selection rejection, Start Again |
| History, corrections and recovery | Successful completion and aborted retake, latest effective result, search, correction audit, own-only operator correction, supervisor scope, admin access, closing tab does not abort, authorized supervisor recovery |
| Equipment and session isolation | Busy replacement rejected, component correction preserves sequence/old device snapshot, late prefix change rejected, release before Start, delete pending, next-session suggestions without old prefix, separate numbering and no carry-over, closed session rejects Pick |

## Test results and limits

Local backend: 88 passed, 74 skipped (no PostgreSQL database), 162 collected.
Strict standalone TypeScript API/configuration/utility checks passed. npm
installation attempt timed out (exit 124). Existing frontend typecheck/test/build
attempted; missing vite/client and Vitest because npm dependencies are unavailable. Chromium + Playwright launched and
passed a static-page smoke check; Python compile and collection of the six new
journeys passed. This is **not** a successful run of the actual application.
No live PostgreSQL or complete built frontend available locally. The six
browser journeys require the new GitHub Actions job. Original backend, frontend
and migration sources remain unchanged; the two previous CI workflows remain.

Acceptance: all 162 backend tests, 60 Vitest tests, full TypeScript and Vite
build, and all six browser journeys pass in fresh CI. Total expected 228 test
cases across three suites, not a verified total at packaging.

## Manual pilot checks still required

1. Real Supabase project: sign-in, refresh, expiration, sign-out, role provisioning
   and session assignments with provisioned accounts. No public sign-up.
2. Real operator devices: audible alarm, visual expiry, foreground/background,
   screen lock/sleep, reconnect, mobile responsiveness and browser tab behavior.
   Do not assume a web timer can alarm while an OS suspends a browser.
3. Restricted database role, migration upgrade and restore on a non-production
   project; production credential and CORS review. Performance/load testing.
4. Check operator actual captured minutes/cycles against tracker expectations,
   correction and effective retake behavior with representative recording work.
5. Phase 4 reporting and exports remain unimplemented; Phase 5 pilot remains
   pending. Simplified Operator ID/password authentication is deferred, not
   silently implemented or certified by synthetic tests.

## Decisions

Testing-only incremental release. Browser suite is Python Playwright to share the
existing pytest toolchain and avoid adding a new Node test dependency. Separate
CI job and disposable database so tests cannot interfere with the existing suite.
Test auth provider is intentionally simulated; no production bypass is present.
The six journeys are test scenarios with multiple assertions, not exhaustive
proof of every requirement. Any failure should be inspected before merging.
