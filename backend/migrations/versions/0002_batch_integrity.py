"""Enforce immutable generation context, including NULL workstation equality.

The original revision remains untouched. Apply while writers are stopped.
"""
from alembic import op

revision = '0002_batch_integrity'
down_revision = '0001_foundation'
branch_labels = None
depends_on = None


def upgrade():
    # Validate historical data before installing the trigger; never silently rewrite it.
    op.execute('LOCK TABLE "drop".generation_batch, "drop".task IN SHARE ROW EXCLUSIVE MODE')
    op.execute('''DO $$ BEGIN
      IF EXISTS (
        SELECT 1 FROM "drop".task t JOIN "drop".generation_batch b ON b.id=t.batch_id
        WHERE (t.session_id,t.environment_id,t.workstation_id,t.operation_id)
          IS DISTINCT FROM (b.session_id,b.environment_id,b.workstation_id,b.operation_id)
      ) THEN
        RAISE EXCEPTION 'Existing DROP task/batch context mismatch. Review records before migration.';
      END IF;
    END; $$''')
    op.execute('''CREATE FUNCTION "drop".check_task_batch_context() RETURNS trigger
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
    END; $$''')
    op.execute('''CREATE TRIGGER check_task_batch_context
      BEFORE INSERT OR UPDATE OF batch_id,session_id,environment_id,workstation_id,operation_id
      ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".check_task_batch_context()''')
    op.execute('''CREATE FUNCTION "drop".prevent_batch_context_change() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog AS $$
    BEGIN
      IF (OLD.session_id,OLD.environment_id,OLD.workstation_id,OLD.operation_id)
        IS DISTINCT FROM (NEW.session_id,NEW.environment_id,NEW.workstation_id,NEW.operation_id) THEN
        RAISE EXCEPTION 'Generation batch context is immutable'
          USING ERRCODE='23514', CONSTRAINT='ck_batch_context_immutable';
      END IF;
      RETURN NEW;
    END; $$''')
    op.execute('''CREATE TRIGGER prevent_batch_context_change
      BEFORE UPDATE OF session_id,environment_id,workstation_id,operation_id
      ON "drop".generation_batch FOR EACH ROW EXECUTE FUNCTION "drop".prevent_batch_context_change()''')


def downgrade():
    # Removes only the new protection, never historical records.
    op.execute('DROP TRIGGER prevent_batch_context_change ON "drop".generation_batch')
    op.execute('DROP FUNCTION "drop".prevent_batch_context_change()')
    op.execute('DROP TRIGGER check_task_batch_context ON "drop".task')
    op.execute('DROP FUNCTION "drop".check_task_batch_context()')
