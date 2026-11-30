"""Completion-only numbering; temporary exclusive task selections.
Previously persisted IDs remain immutable. Drain running work before upgrade.
"""
from alembic import op
revision='0004_completion_identity'
down_revision='0003_gripper_identity'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('''LOCK TABLE "drop".work_session, "drop".gripper_allocation, "drop".task, "drop".task_attempt IN SHARE ROW EXCLUSIVE MODE''')
    op.execute('''DO $$ BEGIN IF EXISTS (SELECT 1 FROM "drop".task_attempt WHERE state='in_progress') THEN RAISE EXCEPTION 'Finish or abort running attempts before Phase 2.3 migration'; END IF; END; $$''')
    op.execute('''ALTER TABLE "drop".task DROP CONSTRAINT ck_task_identity, ADD CONSTRAINT uq_task_id_allocation UNIQUE(id,allocation_id), ADD CONSTRAINT ck_task_identity CHECK (((task_seq IS NULL AND task_prefix IS NULL) OR (task_seq IS NOT NULL AND task_seq>=1 AND task_prefix IS NOT NULL AND first_started_at IS NOT NULL)) AND ((status IN ('pending','deleted') AND task_seq IS NULL AND first_started_at IS NULL) OR (status IN ('in_progress','incomplete','voided') AND first_started_at IS NOT NULL) OR (status IN ('completed','retake_ready') AND task_seq IS NOT NULL)))''')
    op.execute('''ALTER TABLE "drop".gripper_allocation ADD COLUMN trinet text, ADD COLUMN sd_cards jsonb''')
    op.execute('''CREATE FUNCTION "drop".protect_completed_identity() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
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
    END; $$''')
    op.execute('''CREATE TRIGGER protect_completed_identity BEFORE INSERT OR UPDATE OF task_seq,task_prefix,first_started_at ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".protect_completed_identity()''')
    op.execute('''CREATE TABLE "drop".task_selection (
      id uuid CONSTRAINT pk_task_selection PRIMARY KEY,
      actor_id uuid NOT NULL CONSTRAINT uq_task_selection_actor_id UNIQUE CONSTRAINT fk_task_selection_actor_id REFERENCES "drop".app_user(id),
      task_id uuid NOT NULL CONSTRAINT uq_task_selection_task_id UNIQUE,
      allocation_id uuid NOT NULL CONSTRAINT uq_task_selection_allocation_id UNIQUE CONSTRAINT fk_task_selection_allocation_id REFERENCES "drop".gripper_allocation(id),
      picked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      CONSTRAINT fk_selection_task_allocation FOREIGN KEY(task_id,allocation_id) REFERENCES "drop".task(id,allocation_id))''')
    op.execute('''REVOKE ALL ON "drop".task_selection FROM PUBLIC''')

def downgrade():
    raise RuntimeError('Restore verified backup instead of reverting completion numbering')
