BEGIN;

-- Running upgrade 0003_gripper_identity -> 0004_completion_identity

LOCK TABLE "drop".work_session, "drop".gripper_allocation, "drop".task, "drop".task_attempt IN SHARE ROW EXCLUSIVE MODE;

DO $$ BEGIN IF EXISTS (SELECT 1 FROM "drop".task_attempt WHERE state='in_progress') THEN RAISE EXCEPTION 'Finish or abort running attempts before Phase 2.3 migration'; END IF; END; $$;

ALTER TABLE "drop".task DROP CONSTRAINT ck_task_identity, ADD CONSTRAINT uq_task_id_allocation UNIQUE(id,allocation_id), ADD CONSTRAINT ck_task_identity CHECK (((task_seq IS NULL AND task_prefix IS NULL) OR (task_seq IS NOT NULL AND task_seq>=1 AND task_prefix IS NOT NULL AND first_started_at IS NOT NULL)) AND ((status IN ('pending','deleted') AND task_seq IS NULL AND first_started_at IS NULL) OR (status IN ('in_progress','incomplete','voided') AND first_started_at IS NOT NULL) OR (status IN ('completed','retake_ready') AND task_seq IS NOT NULL)));

ALTER TABLE "drop".gripper_allocation ADD COLUMN trinet text, ADD COLUMN sd_cards jsonb;

CREATE FUNCTION "drop".protect_completed_identity() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
    BEGIN
      IF TG_OP='INSERT' THEN
        IF NEW.task_seq IS NOT NULL THEN
          RAISE EXCEPTION 'New tasks cannot have a permanent Task ID' USING ERRCODE='23514', CONSTRAINT='ck_task_completion_identity';
        END IF;
        RETURN NEW;
      END IF;
      IF OLD.task_seq IS NOT NULL AND (OLD.task_seq,OLD.task_prefix) IS DISTINCT FROM (NEW.task_seq,NEW.task_prefix) THEN
        RAISE EXCEPTION 'Permanent Task ID is immutable' USING ERRCODE='23514', CONSTRAINT='ck_task_completion_identity';
      END IF;
      IF OLD.first_started_at IS NOT NULL AND OLD.first_started_at IS DISTINCT FROM NEW.first_started_at THEN
        RAISE EXCEPTION 'First Start timestamp is immutable' USING ERRCODE='23514', CONSTRAINT='ck_task_completion_identity';
      END IF;
      IF OLD.task_seq IS NULL AND NEW.task_seq IS NOT NULL AND (NEW.status<>'completed' OR NOT EXISTS (
        SELECT 1 FROM "drop".task_attempt a WHERE a.task_id=NEW.id AND a.state='completed'
      )) THEN
        RAISE EXCEPTION 'Permanent Task ID requires a completed attempt' USING ERRCODE='23514', CONSTRAINT='ck_task_completion_identity';
      END IF;
      RETURN NEW;
    END; $$;

CREATE TRIGGER protect_completed_identity BEFORE INSERT OR UPDATE OF task_seq,task_prefix,first_started_at ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".protect_completed_identity();

CREATE TABLE "drop".task_selection (
      id uuid CONSTRAINT pk_task_selection PRIMARY KEY,
      actor_id uuid NOT NULL CONSTRAINT uq_task_selection_actor_id UNIQUE CONSTRAINT fk_task_selection_actor_id REFERENCES "drop".app_user(id),
      task_id uuid NOT NULL CONSTRAINT uq_task_selection_task_id UNIQUE,
      allocation_id uuid NOT NULL CONSTRAINT uq_task_selection_allocation_id UNIQUE CONSTRAINT fk_task_selection_allocation_id REFERENCES "drop".gripper_allocation(id),
      picked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      CONSTRAINT fk_selection_task_allocation FOREIGN KEY(task_id,allocation_id) REFERENCES "drop".task(id,allocation_id));

REVOKE ALL ON "drop".task_selection FROM PUBLIC;

UPDATE alembic_version SET version_num='0004_completion_identity' WHERE alembic_version.version_num = '0003_gripper_identity';

COMMIT;

