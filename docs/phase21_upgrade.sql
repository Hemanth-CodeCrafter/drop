BEGIN;

-- Running upgrade 0001_foundation -> 0002_batch_integrity

LOCK TABLE "drop".generation_batch, "drop".task IN SHARE ROW EXCLUSIVE MODE;

DO $$ BEGIN
      IF EXISTS (
        SELECT 1 FROM "drop".task t JOIN "drop".generation_batch b ON b.id=t.batch_id
        WHERE (t.session_id,t.environment_id,t.workstation_id,t.operation_id)
          IS DISTINCT FROM (b.session_id,b.environment_id,b.workstation_id,b.operation_id)
      ) THEN
        RAISE EXCEPTION 'Existing DROP task/batch context mismatch. Review records before migration.';
      END IF;
    END; $$;

CREATE FUNCTION "drop".check_task_batch_context() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$
    BEGIN
      IF NOT EXISTS (
        SELECT 1 FROM "drop".generation_batch b WHERE b.id=NEW.batch_id
          AND (b.session_id,b.environment_id,b.workstation_id,b.operation_id)
          IS NOT DISTINCT FROM (NEW.session_id,NEW.environment_id,NEW.workstation_id,NEW.operation_id)
      ) THEN
        RAISE EXCEPTION 'Task context differs from generation batch'
          USING ERRCODE='23514', CONSTRAINT='ck_task_batch_context';
      END IF;
      RETURN NEW;
    END; $$;

CREATE TRIGGER check_task_batch_context
      BEFORE INSERT OR UPDATE OF batch_id,session_id,environment_id,workstation_id,operation_id
      ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".check_task_batch_context();

CREATE FUNCTION "drop".prevent_batch_context_change() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$
    BEGIN
      IF (OLD.session_id,OLD.environment_id,OLD.workstation_id,OLD.operation_id)
        IS DISTINCT FROM (NEW.session_id,NEW.environment_id,NEW.workstation_id,NEW.operation_id) THEN
        RAISE EXCEPTION 'Generation batch context is immutable'
          USING ERRCODE='23514', CONSTRAINT='ck_batch_context_immutable';
      END IF;
      RETURN NEW;
    END; $$;

CREATE TRIGGER prevent_batch_context_change
      BEFORE UPDATE OF session_id,environment_id,workstation_id,operation_id
      ON "drop".generation_batch FOR EACH ROW EXECUTE FUNCTION "drop".prevent_batch_context_change();

UPDATE alembic_version SET version_num='0002_batch_integrity' WHERE alembic_version.version_num = '0001_foundation';

COMMIT;

