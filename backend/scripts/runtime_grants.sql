-- Run as migration owner after creating a separate LOGIN role named drop_runtime.
-- Never use an owner, postgres, or Supabase service-role DB credential in FastAPI.
REVOKE ALL ON SCHEMA "drop" FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA "drop" FROM PUBLIC;
-- Reset direct privileges before applying the allow-list. Inherited privileges and ownership
-- must be checked separately by the deployment administrator.
REVOKE ALL ON SCHEMA "drop" FROM drop_runtime;
REVOKE ALL ON ALL TABLES IN SCHEMA "drop" FROM drop_runtime;
REVOKE UPDATE (next_task_seq) ON "drop".work_session FROM drop_runtime;
GRANT USAGE ON SCHEMA "drop" TO drop_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA "drop" TO drop_runtime;
GRANT INSERT ON "drop".work_session, "drop".gripper_allocation, "drop".generation_batch, "drop".generation_batch_input,
 "drop".task, "drop".task_material, "drop".task_attempt, "drop".attempt_device,
 "drop".audit_event, "drop".idempotency_record, "drop".task_selection TO drop_runtime;
-- Column-level UPDATE permits row locking but prevents rewriting immutable identity or context.
GRANT UPDATE (status, closed_at, closed_by) ON "drop".work_session TO drop_runtime;
GRANT UPDATE (status, task_prefix, task_seq, first_started_at, deleted_at, void_reason) ON "drop".task TO drop_runtime;
GRANT UPDATE (performer_id, state, started_at, ended_at, cycles, captured_minutes, abort_reason) ON "drop".task_attempt TO drop_runtime;

GRANT UPDATE (next_task_seq) ON "drop".gripper_allocation TO drop_runtime;

-- Selection rows are ephemeral, audit history is immutable.
GRANT DELETE ON "drop".task_selection TO drop_runtime;
-- Phase 3D catalogue commands (authorization enforced by FastAPI).
GRANT INSERT ON "drop".site, "drop".environment, "drop".workstation, "drop".shift, "drop".site_environment, "drop".site_shift TO drop_runtime;
-- Phase 3E: immutable operation presets created only by authorized generation commands.
GRANT INSERT ON "drop".operation, "drop".operation_role TO drop_runtime;
-- Phase 3E.1: audited equipment corrections, prefix/active-work guard in revision 0006.
-- Session and allocation UUIDs remain immutable to runtime.
REVOKE UPDATE (id, session_id) ON "drop".gripper_allocation FROM drop_runtime;
GRANT UPDATE (prefix, umi_left, umi_right, trinet, sd_cards) ON "drop".gripper_allocation TO drop_runtime;
-- Phase 3F: finish timestamp and prepared retake duration, guarded by revision 0007.
GRANT UPDATE (finished_at, allocated_seconds) ON "drop".task_attempt TO drop_runtime;

-- Phase 3G: append-only measurement correction records.
REVOKE UPDATE (id, attempt_id, field, old_value, new_value, reason, author_id, created_at) ON "drop".attempt_correction FROM drop_runtime;
REVOKE UPDATE (session_id, user_id, assigned_by, assigned_at) ON "drop".session_assignment FROM drop_runtime;
GRANT INSERT ON "drop".attempt_correction TO drop_runtime;
-- Only session creation may insert its creator assignment through the API.
-- No endpoint grants arbitrary session memberships, and updates/deletes remain denied.
GRANT INSERT (session_id, user_id, assigned_by) ON "drop".session_assignment TO drop_runtime;
