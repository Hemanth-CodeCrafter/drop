# DROP: decisions register

Status key: APPROVED (in the master prompt) · DEFAULT (review's recommended default, used until you decide; changing it is cheap only before the schema exists) · OPEN.

## Workbook findings (from profiling UMI Tracker, 23 sheets)
- ~8,165 execution rows across shift sheets. Four shifts appear: 2AM-8AM, 8AM-2PM, 2PM-8PM, 8PM-2AM (the last crosses midnight).
- **More than one site** is in use (e.g. "Site-1(BNB)", "Paragaon"). The review assumed one site; this likely needs a `site` scope. **OPEN (#19)**.
- Task ID formats are inconsistent: `A-01`, `A_53`, `f-27`, prefixes A-J seen. Prefix meaning is unknown. **OPEN (#2)**.
- ~1,989 distinct free-text "Task type" strings after lower-casing (e.g. "wipe the dining table with cloth" vs "wiping"); "Items used" is free text with quantities ("2 bourbon and 2 green cream"). Needs a human-approved mapping table; not auto-merged.
- Each execution row carries UMI left/right, 3 SD cards and a Trinet number, so device traceability appears needed in v1. **OPEN (#13)**.
- Workbook "Total Time Captured" is whole minutes; Start→Complete elapsed is in seconds. Treated as two measures. **OPEN (#11)**.

## Decisions (rev. 3, user-confirmed items marked APPROVED)
| # | Topic | Status | Value |
|---|---|---|---|
| 1 | Session scope | APPROVED | date + shift + site; operator identity is not part of the key |
| 2 | Task ID | APPROVED | one sequence per Work Session; prefix configurable, no business meaning |
| 3 | Duplicate scope | APPROVED (initial) | session + environment + workstation + operation + normalized signature; completed tasks stay in detection; future supervisor regeneration is separate |
| 4 | Who starts | APPROVED | operator in assigned session; supervisor/admin broader |
| 5 | Complete/Abort | APPROVED | performing operator owns; supervisor/admin administrative |
| 6 | Running attempts | APPROVED | one per operator, DB partial unique index, own migration |
| 7-8 | Closed sessions | APPROVED | no generate/start/start-again/retake; reopen = explicit audited supervisor/admin action |
| 9 | Retake | APPROVED | creates next attempt NOT STARTED (no timestamp, no timer); Start required |
| 10-12 | Durations, cycles, captured time | APPROVED | stored separately; captured-time semantics PENDING |
| 13 | Devices | APPROVED | optional attempt-level UMI left/right, SD card, Trinet |
| 17 | Shift list | OPEN | stored as data; 4 shifts seen in workbook |
| 18 | Midnight | APPROVED | session_date = day the shift started |

## Provisional, still unconfirmed (not frozen anywhere)
- Task status `retake_ready` is my engineering representation of "completed task with a not-started attempt".
- `cancel_retake` (attempt kept as `cancelled`) is my proposed exit so a not-started retake is never stranded.
- Start Again (after an aborted first attempt) currently creates and starts in one step; may need the same two-step flow as Retake.
- Permission rows marked provisional in `domain/policy.py` (generate, delete pending, close session, reports, start again, retake).
- Who assigns operators to sessions, regeneration workflow, issue workflow, login identifier/password reset, outage tolerance, retention, workbook migration scope, whether Retake may be repeated while a retake attempt is pending (currently refused).
