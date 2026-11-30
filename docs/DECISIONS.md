> **Phase 2.3 precedence (user-confirmed):** completion-based ID assignment replaces first-Start assignment. Pick displays provisional ID, Start records attempt only, Complete commits ID/counter. Switching unfinished work aborts it, releases the ID, returns it to available list and provides explicit notification. Equipment is UMI Left/Right, SD cards, Trinet and prefix; no separate gripper name. Assigned operators or supervisors can enter it. Per-equipment scope, operator attribution, current-batch-only singles/pairs/roles, and uppercase descriptions retained. Supervisors/admins can create sites (3D). Auth simplification postponed. See [PHASE23_REPORT.md](PHASE23_REPORT.md) for precise rules, choices and limits. Earlier conflicting statements below are historical.

> **Phase 2.2 precedence:** the earlier session-wide prefix/counter and duplicate scope are superseded by the approved session-scoped gripper allocation identity and per-allocation sequence. See [PHASE22_REPORT.md](PHASE22_REPORT.md) for the current business decisions, schema/API changes, migration policy and unresolved items. The remainder of this document preserves earlier planning context.

# DROP: decisions register

> Historical foundation register. The consolidated context and subsequent Phase 2/2.1 implementation reports take precedence. A developer-marked approval is not independent business confirmation.

Status key: APPROVED (in the master prompt) · DEFAULT (review's recommended default, used until you decide; changing it is cheap only before the schema exists) · OPEN.

## Workbook findings (historical profiling subset; workbook contains 32 sheets)
- ~8,165 execution rows across shift sheets. Four shifts appear: 2AM-8AM, 8AM-2PM, 2PM-8PM, 8PM-2AM (the last crosses midnight).
- **More than one site** is in use (e.g. "Site-1(BNB)", "Paragaon"). The review assumed one site; this likely needs a `site` scope. Session scope including site is now approved; catalogue-to-site relationships remain open.
- Task ID formats are inconsistent: `A-01`, `A_53`, `f-27`, prefixes A-J seen. Prefix meaning is unknown. **OPEN (#2)**.
- ~1,989 distinct free-text "Task type" strings after lower-casing (e.g. "wipe the dining table with cloth" vs "wiping"); "Items used" is free text with quantities ("2 bourbon and 2 green cream"). Needs a human-approved mapping table; not auto-merged.
- Each execution row carries UMI left/right, 3 SD cards and a Trinet number, so device traceability appears needed in v1. **OPEN (#13)**.
- Workbook "Total Time Captured" is whole minutes; Start→Complete elapsed is in seconds. Treated as two measures. **OPEN (#11)**.

## Decisions (rev. 3, user-confirmed items marked APPROVED)
| # | Topic | Status | Value |
|---|---|---|---|
| 1 | Session scope | APPROVED | date + shift + site; operator identity is not part of the key |
| 2 | Task ID | APPROVED / OPEN | one sequence per Work Session; prefix configurable as an engineering choice, exact meaning unresolved |
| 3 | Duplicate scope | APPROVED (initial) | session + environment + workstation + operation + normalized signature; completed tasks stay in detection; future supervisor regeneration is separate |
| 4 | Who starts | APPROVED / OPEN | operator assignment required by current policy; cross-generator ownership remains unresolved; supervisor/admin broader |
| 5 | Complete/Abort | APPROVED | performing operator owns; supervisor/admin administrative |
| 6 | Running attempts | APPROVED | one per operator, DB partial unique index, own migration |
| 7-8 | Closed sessions | APPROVED | no generate/start/start-again/retake; reopen = explicit audited supervisor/admin action |
| 9 | Retake | APPROVED | creates next attempt NOT STARTED (no timestamp, no timer); Start required |
| 10-12 | Durations, cycles, captured time | APPROVED | stored separately; captured-time semantics PENDING |
| 13 | Devices | ENGINEERING / OPEN | optional attempt-level UMI left/right, SD cards, Trinet supported; mandatory collection workflow unresolved |
| 17 | Shift list | OPEN | stored as data; 4 shifts seen in workbook |
| 18 | Midnight | APPROVED | session_date = day the shift started |

## Provisional, still unconfirmed (not frozen anywhere)
- Task status `retake_ready` is my engineering representation of "completed task with a not-started attempt".
- `cancel_retake` / `cancelled` were proposed in the foundation, but are not approved and are excluded from the current API and schema.
- Start Again after an abort delegates to the normal Start transition. Starting a prepared retake activates its existing attempt, not a new attempt.
- Permission rows marked provisional in `domain/policy.py` (generate, delete pending, close session, reports, start again, retake).
- Who assigns operators to sessions, regeneration workflow, issue workflow, login identifier/password reset, outage tolerance, retention, workbook migration scope, prepared-retake session closure policy. A second Retake while a retake attempt is pending is refused under the approved lifecycle.

## Phase 3D site configuration
- APPROVED: administrators and supervisors can create new sites. Site names are records, not frontend constants. Original RAW site strings are preserved in the initial migration.
- PROVISIONAL: same roles may create environments, workstations and shifts. Operator or supervisor may enter equipment under existing session authorization. No new Gripper Name field.
- ENGINEERING: site-specific environment and shift bindings, legacy unbound catalogue entries remain shared. Site-specific schedule replaces shared shift choices for new sessions. Site/shift definitions are configurable; observed four shift windows are optional seed data, not approved immutable defaults.
- DEFERRED: site deactivation/rename, assignment management UI, authentication simplification (3C), generation (3E), interactive picking/execution and abort notification (3F).

## Phase 3E revised — approved dynamic operations (supersedes fixed operation catalogue)
- Operators can enter new task types in their assigned open session and reuse shared saved presets. Task type is separate from material pattern (individual, unordered pairs, named roles). New role names are configurable; title default is provided with optional template customization.
- Different normalized operation names are different tasks even when all other context and materials match. NFKC/casefold/whitespace variants of the same name are not new operations. Duplicate scope remains session + equipment + environment + workstation + normalized operation + material signature. Signature includes pattern and named role assignments; template changes do not change identity. Same named role assignments reordered remain duplicates. Current batch isolation and completion-only IDs unchanged.
- Presets are immutable variants in existing tables; creation occurs at confirmation, not preview. Service-level cross-preset duplicate protection uses session locks; database uniqueness remains per preset. No direct database writes supported. See PHASE3E_REPORT.md.
