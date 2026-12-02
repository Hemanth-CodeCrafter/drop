"""Operator-scoped generation; preserve existing tasks, attempts and IDs."""
from alembic import op
revision='0008_shift_handover'
down_revision='0007_execution_finish'
branch_labels=None
depends_on=None


def upgrade():
    # Stop all writers before applying. The migration is transactional.
    op.execute('LOCK TABLE "drop".generation_batch, "drop".task, "drop".task_attempt, "drop".task_selection IN SHARE ROW EXCLUSIVE MODE')
    op.execute('''DO $$ BEGIN IF EXISTS (SELECT 1 FROM "drop".task_attempt WHERE state='in_progress') OR EXISTS (SELECT 1 FROM "drop".task_selection) THEN RAISE EXCEPTION 'Finish/abort and release selected tasks before shift handover migration'; END IF; END; $$''')
    op.execute('ALTER TABLE "drop".generation_batch ADD CONSTRAINT uq_batch_id_requester UNIQUE(id,requested_by)')
    op.execute('ALTER TABLE "drop".task ADD COLUMN generated_by uuid')
    op.execute('UPDATE "drop".task t SET generated_by=b.requested_by FROM "drop".generation_batch b WHERE b.id=t.batch_id')
    op.execute('ALTER TABLE "drop".task ALTER COLUMN generated_by SET NOT NULL, ADD CONSTRAINT fk_task_batch_requester FOREIGN KEY(batch_id,generated_by) REFERENCES "drop".generation_batch(id,requested_by)')
    # A legacy insert without the new field derives its immutable owner from the batch.
    op.execute('''CREATE FUNCTION "drop".protect_task_generator() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN
      IF TG_OP='UPDATE' THEN
        IF NEW.generated_by IS DISTINCT FROM OLD.generated_by THEN RAISE EXCEPTION 'Task generator is immutable' USING ERRCODE='23514', CONSTRAINT='ck_task_generator_immutable'; END IF;
      ELSIF NEW.generated_by IS NULL THEN
        SELECT requested_by INTO NEW.generated_by FROM "drop".generation_batch WHERE id=NEW.batch_id;
      END IF;
      RETURN NEW;
    END; $$''')
    op.execute('CREATE TRIGGER protect_task_generator BEFORE INSERT OR UPDATE OF generated_by ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".protect_task_generator()')
    op.execute('DROP INDEX "drop".uq_task_duplicate')
    op.execute('''CREATE UNIQUE INDEX uq_task_duplicate ON "drop".task(session_id,allocation_id,environment_id,workstation_id,operation_id,generated_by,signature_hash) NULLS NOT DISTINCT WHERE status<>'deleted' ''')
    # Deleted aborted tasks retain first Start and all attempts, but cannot have a permanent ID.
    op.execute('''ALTER TABLE "drop".task DROP CONSTRAINT ck_task_identity, ADD CONSTRAINT ck_task_identity CHECK (((task_seq IS NULL AND task_prefix IS NULL) OR (task_seq IS NOT NULL AND task_seq>=1 AND task_prefix IS NOT NULL AND first_started_at IS NOT NULL)) AND ((status='pending' AND task_seq IS NULL AND first_started_at IS NULL) OR (status='deleted' AND task_seq IS NULL) OR (status IN ('in_progress','incomplete','voided') AND first_started_at IS NOT NULL) OR (status IN ('completed','retake_ready') AND task_seq IS NOT NULL)))''')
    # Strengthen deletion at the database boundary too; no completed or open attempts.
    op.execute('''CREATE FUNCTION "drop".protect_task_deletion() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN
      IF OLD.status='deleted' AND NEW.status<>'deleted' THEN RAISE EXCEPTION 'Deleted tasks cannot be restored' USING ERRCODE='23514', CONSTRAINT='ck_task_delete_safe'; END IF;
      IF NEW.status='deleted' AND OLD.status<>'deleted' AND (OLD.status NOT IN ('pending','incomplete') OR OLD.task_seq IS NOT NULL OR EXISTS (SELECT 1 FROM "drop".task_selection WHERE task_id=OLD.id) OR EXISTS (SELECT 1 FROM "drop".task_attempt WHERE task_id=OLD.id AND state<>'aborted') OR NOT EXISTS (SELECT 1 FROM "drop".work_session WHERE id=OLD.session_id AND status='open')) THEN
        RAISE EXCEPTION 'Only uncompleted, unselected tasks in an open session can be deleted' USING ERRCODE='23514', CONSTRAINT='ck_task_delete_safe';
      END IF;
      RETURN NEW;
    END; $$''')
    op.execute('CREATE TRIGGER protect_task_deletion BEFORE UPDATE OF status ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".protect_task_deletion()')


def downgrade():
    raise RuntimeError('Restore a verified backup; operator-specific duplicates cannot be collapsed safely')
