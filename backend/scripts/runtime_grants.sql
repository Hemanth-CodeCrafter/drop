-- Run as migration owner after creating a separate LOGIN role named drop_runtime.
-- Never use an owner, postgres, or Supabase service-role DB credential in FastAPI.
REVOKE ALL ON SCHEMA "drop" FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA "drop" FROM PUBLIC;
GRANT USAGE ON SCHEMA "drop" TO drop_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA "drop" TO drop_runtime;
GRANT INSERT ON "drop".work_session, "drop".generation_batch, "drop".generation_batch_input,
 "drop".task, "drop".task_material, "drop".task_attempt, "drop".attempt_device,
 "drop".audit_event, "drop".idempotency_record TO drop_runtime;
GRANT UPDATE ON "drop".work_session, "drop".task, "drop".task_attempt TO drop_runtime;
-- Explicitly revoke previous broad grants if this is a reused role.
REVOKE DELETE, TRUNCATE ON ALL TABLES IN SCHEMA "drop" FROM drop_runtime;
REVOKE UPDATE ON "drop".audit_event, "drop".attempt_correction, "drop".generation_batch,
 "drop".generation_batch_input, "drop".task_material, "drop".idempotency_record FROM drop_runtime;
