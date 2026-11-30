> **Phase 3E.1 precedence:** revision 0006 protects allocation corrections; session allocation UUID and counter remain the numbering and duplicate scope. Equipment values are independently editable through the authorized command, not the immutable Task ID. New environment/station names reuse existing site/environment relationships. See [PHASE3E1_REPORT.md](PHASE3E1_REPORT.md).

> **Phase 2.3 precedence:** revision 0004 adds task_selection, optional equipment Trinet/SD defaults, completion-only permanent identity constraint/trigger. `task_seq`/`task_prefix` remain null until first successful completion, `first_started_at` records first actual Start independently. Legacy IDs preserved. One selected task per actor and equipment (engineering choice). See [PHASE23_REPORT.md](PHASE23_REPORT.md). Older diagrams and lifecycle descriptions below are historical.

> **Phase 2.2 precedence:** the earlier session-wide prefix/counter and duplicate scope are superseded by the approved session-scoped gripper allocation identity and per-allocation sequence. See [PHASE22_REPORT.md](PHASE22_REPORT.md) for the current business decisions, schema/API changes, migration policy and unresolved items. The remainder of this document preserves earlier planning context.

# DROP: database schema design (historical draft v2)

> Historical design, not the authoritative deployed schema. The frozen `0001_foundation.py` and additive `0002_batch_integrity.py` migrations, `backend/app/models.py`, and the Phase 2/2.1 reports define the current implementation. In particular, voided tasks retain duplicate protection, `cancelled` is not an attempt state, `issue` is deferred, and no material master exists. Phase 2.1 also enforces immutable batch context with triggers.

Tags: **[A]** approved business constraint · **[E]** engineering choice · **[P]** provisional (pending confirmation; keep easy to change: named indexes/constraints, one migration each).
Private schema `drop`; Supabase Data API off. UUID PKs [E]. States are `text` + CHECK, never DB enums [E]. No ON DELETE CASCADE [A]. Instants `timestamptz` UTC, shown in Asia/Kolkata [A]. App DB role: no DELETE on history tables, no UPDATE/DELETE on audit_event and attempt_correction [A].

## Tables
| Table | Columns (nullable marked ?) | Keys / constraints / indexes | Deletion |
|---|---|---|---|
| site [A] | id, name | UNIQUE(name) | retire flag |
| shift [A] | id, name, start_time, end_time, active | UNIQUE(name); CHECK start<>end. Definitions are data, not constants [P: list of shifts unconfirmed] | retire flag |
| app_user | id, auth_user_id, operator_code, display_name, role, is_active | UNIQUE(auth_user_id), UNIQUE(operator_code); CHECK role IN (operator,supervisor,administrator) [A]; role/active read from here on every request [E] | never once referenced |
| work_session [A] | id, session_date, shift_id, site_id, status, timezone, shift_start/shift_end (copied), next_task_seq, closed_at?, closed_by? | **UNIQUE(session_date, shift_id, site_id)** [A]; CHECK status IN (open,closed); CHECK next_task_seq>=1; session_date = day the shift STARTED [A]. Operator identity is NOT part of the key [A] | never |
| session_assignment [E] | session_id, user_id, assigned_by, assigned_at | PK(session_id,user_id). Backs "operator authorized/assigned to session" [A]. Who creates assignments is an open process question [P] | never |
| environment | id, name, normalized_name | UNIQUE(normalized_name) | retire flag |
| workstation | id, environment_id, name | UNIQUE(environment_id,name); UNIQUE(id,environment_id) [E] | retire flag |
| operation | id, code, name, pattern, group_size?, title_template, active | UNIQUE(code); CHECK pattern IN (single,group,roles) [A]; CHECK group_size>=2 when group | retire flag |
| operation_role | operation_id, role_key, position | UNIQUE(operation_id,role_key), UNIQUE(operation_id,position) | with operation |
| generation_batch | id, session_id, environment_id, workstation_id, operation_id, requested_by, request_key, created_count, skipped_count, created_at | UNIQUE(requested_by,request_key) [E]; immutable | never |
| generation_batch_input | batch_id, role_key?, position, name_display, name_normalized | exactly the names supplied [A current-batch-only]. No Material table [A] | never |
| task | id, session_id, batch_id, environment_id, workstation_id, operation_id, status, title_body, signature, task_prefix?, task_seq?, first_started_at?, deleted_at?, void_reason? | status CHECK IN (pending,in_progress,completed,incomplete,retake_ready[E],voided,deleted); CHECK prefix/seq/first_started_at all NULL or all set; pending/deleted ⇒ seq NULL, other ⇒ NOT NULL [A]; **UNIQUE(session_id,task_seq)** WHERE seq NOT NULL [A, one sequence per session]; composite FK (workstation_id,environment_id) [E]; **duplicate partial UNIQUE (session_id, environment_id, workstation_id, operation_id, signature) WHERE status NOT IN (deleted,voided)** [A initial scope; completed tasks stay in detection; named so the scope can change] | soft-delete pending only [A] |
| task_material | task_id, position, role_key?, name_display, name_normalized | UNIQUE(task_id,position) [A names stored directly] | never |
| task_attempt | id, task_id, attempt_number, performer_id, state, allocated_seconds, started_at?, ended_at?, cycles?, captured_minutes?, abort_reason?, invalid, invalid_reason? | UNIQUE(task_id,attempt_number) [A]; state CHECK IN (not_started,in_progress,completed,aborted,cancelled[P]); **not_started ⇒ started_at NULL** [A retake rule]; in_progress ⇒ started_at set, ended_at NULL; completed ⇒ ended_at>=started_at; partial UNIQUE(task_id) WHERE state IN (not_started,in_progress) [E, one open attempt per task]; **partial UNIQUE(performer_id) WHERE state='in_progress'** [A v1; own migration, easy to drop]; allocated_seconds>0; cycles>=0 | never |
| attempt_correction | id, attempt_id, field, old_value, new_value, reason, author_id, created_at | reason NOT NULL; insert-only [A] | never |
| attempt_device [A optional] | attempt_id, umi_left?, umi_right?, sd_cards?, trinet? | PK(attempt_id); every column nullable until the v1 collection workflow is confirmed [A] | never |
| issue [P] | id, task_id?, attempt_id?, type, description, status, reported_by, resolved_by?, resolution?, timestamps | CHECK a target present; workflow states unconfirmed | never |
| idempotency_record | user_id, key, request_hash, status_code, response_json, created_at | UNIQUE(user_id,key) [A] | purged after retention window |
| audit_event | id, actor_id, action, entity_type, entity_id, old_state, new_state, reason?, request_id, idempotency_key?, created_at | insert-only [A]; INDEX(entity_type,entity_id,created_at), (actor_id,created_at) | never |

## Measures kept separate [A]
`allocated_seconds` (target, drives countdown), actual duration = `ended_at - started_at` (derived from server timestamps, never stored from the client), `cycles` (independent count), `captured_minutes` (**semantics pending**; no report may derive or compare it until defined).

## Transactions [A]
Lock order session → task → attempt. First Start: `UPDATE work_session SET next_task_seq = next_task_seq+1 RETURNING` inside the Start transaction, then task_seq/first_started_at set and attempt 1 inserted running. Retake: lock task, verify expected attempt number, insert attempt N+1 as `not_started` (no started_at), task → `retake_ready`. Starting it sets started_at from `clock_timestamp()` read after locks.

## Phase 3E revised operation semantics (supersedes older operation identity description)
`operation` and `operation_role` store reusable immutable presets. Existing schema and five revisions unchanged. Normalized operation name is the business identity across preset IDs, enforced in generation and cross-equipment repeat under the session row lock. Existing database partial unique constraint still applies per preset ID. Role assignments are canonicalized by named role for comparison, while stored signatures/history are preserved. Runtime permissions add INSERT only on operation and operation_role; no UPDATE or DELETE. No schema rewrite or historical migration required.

## Phase 3E.1 workspace and equipment semantics
No new table or rewritten historical row. Migration 0006 adds `protect_allocation_edit` to `gripper_allocation`: reject changed physical details/prefix in closed sessions or while selected/running, and changed prefix after any first Start or consumed number. Existing UUID/session identity and permanent-ID foreign keys/trigger stay intact. Runtime may update only allocation counter plus prefix/UMI/Trinet/SD columns, not allocation UUID/session or attempt devices. The API locks execution then session for corrections, checks expected state, verifies normalized equipment conflicts and writes insert-only audit old/new snapshots with a reason. Component replacements retain allocation UUID/counter. Completed attempts continue inserting their device snapshot; newly aborted attempts insert the allocation defaults at abort, protected from concurrent allocation editing. Legacy absent snapshots remain absent.

`site_environment` and `workstation.environment_id` remain the catalogue hierarchy; new get-or-create command serializes with existing catalogue creation, normalizes names, refuses inactive/ambiguous names, and preserves legacy shared definitions. Generation still uses UUID-based context, not untrusted display text. No changes to task/batch duplicate indexes or operation presets.

## Phase 3F execution finish
Nullable `task_attempt.finished_at` records physical Finish, while state remains `in_progress` until Confirm/Abort. Terminal `ended_at` equals `finished_at` when present. Historical records are untouched; audit records confirmation time. Migration 0007 protects frozen finish and started timer. Existing selection and sequence invariants remain. See PHASE3F_REPORT.md.
