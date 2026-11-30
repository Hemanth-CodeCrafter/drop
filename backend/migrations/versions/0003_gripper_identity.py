"""Allocation-specific task identity. Legacy equipment remains unknown, not invented."""
from alembic import op
revision='0003_gripper_identity'
down_revision='0002_batch_integrity'
branch_labels=None
depends_on=None

def upgrade():
    statements=[
    '''LOCK TABLE "drop".work_session, "drop".generation_batch, "drop".task IN SHARE ROW EXCLUSIVE MODE''',
    '''CREATE TABLE "drop".gripper_allocation (
      id uuid CONSTRAINT pk_gripper_allocation PRIMARY KEY, session_id uuid NOT NULL CONSTRAINT fk_gripper_allocation_session_id REFERENCES "drop".work_session(id),
      prefix text NOT NULL CONSTRAINT ck_gripper_allocation_prefix CHECK (prefix ~ '^[A-Z]{1,8}$'), umi_left text, umi_right text,
      next_task_seq integer NOT NULL DEFAULT 1 CONSTRAINT ck_gripper_allocation_counter CHECK(next_task_seq>=1),
      CONSTRAINT uq_gripper_allocation_session_id UNIQUE(session_id,prefix), CONSTRAINT uq_gripper_allocation_id_session UNIQUE(id,session_id), CONSTRAINT uq_gripper_allocation_id_prefix UNIQUE(id,prefix),
      CONSTRAINT ck_gripper_allocation_equipment CHECK ((umi_left IS NULL AND umi_right IS NULL) OR (umi_left IS NOT NULL AND umi_right IS NOT NULL AND length(trim(umi_left))>0 AND length(trim(umi_right))>0 AND umi_left<>umi_right)))''',
    '''DO $$ BEGIN IF EXISTS (SELECT 1 FROM "drop".task t JOIN "drop".work_session s ON s.id=t.session_id WHERE t.task_seq IS NOT NULL AND (t.task_prefix<>s.prefix OR t.task_seq>=s.next_task_seq)) THEN RAISE EXCEPTION 'Legacy identity inconsistent; review before migration'; END IF; END; $$''',
    '''INSERT INTO "drop".gripper_allocation(id,session_id,prefix,next_task_seq) SELECT id,id,prefix,next_task_seq FROM "drop".work_session s WHERE s.next_task_seq>1 OR EXISTS (SELECT 1 FROM "drop".generation_batch b WHERE b.session_id=s.id)''',
    '''ALTER TABLE "drop".generation_batch ADD COLUMN allocation_id uuid''',
    '''ALTER TABLE "drop".task ADD COLUMN allocation_id uuid''',
    '''UPDATE "drop".generation_batch SET allocation_id=session_id''',
    '''UPDATE "drop".task SET allocation_id=session_id''',
    '''ALTER TABLE "drop".generation_batch ALTER COLUMN allocation_id SET NOT NULL, ADD CONSTRAINT fk_batch_allocation_session FOREIGN KEY(allocation_id,session_id) REFERENCES "drop".gripper_allocation(id,session_id)''',
    '''ALTER TABLE "drop".task ALTER COLUMN allocation_id SET NOT NULL, ADD CONSTRAINT fk_task_allocation_session FOREIGN KEY(allocation_id,session_id) REFERENCES "drop".gripper_allocation(id,session_id), ADD CONSTRAINT fk_task_allocation_prefix FOREIGN KEY(allocation_id,task_prefix) REFERENCES "drop".gripper_allocation(id,prefix)''',
    '''DROP INDEX "drop".uq_task_session_sequence''',
    '''DROP INDEX "drop".uq_task_duplicate''',
    '''CREATE UNIQUE INDEX uq_task_session_sequence ON "drop".task(allocation_id,task_seq) WHERE task_seq IS NOT NULL''',
    '''CREATE UNIQUE INDEX uq_task_duplicate ON "drop".task(session_id,allocation_id,environment_id,workstation_id,operation_id,signature_hash) NULLS NOT DISTINCT WHERE status<>'deleted' ''',
    '''DROP TRIGGER check_task_batch_context ON "drop".task''',
    '''DROP TRIGGER prevent_batch_context_change ON "drop".generation_batch''',
    '''CREATE OR REPLACE FUNCTION "drop".check_task_batch_context() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN
    IF NOT EXISTS(SELECT 1 FROM "drop".generation_batch b WHERE b.id=NEW.batch_id AND (b.session_id,b.allocation_id,b.environment_id,b.workstation_id,b.operation_id) IS NOT DISTINCT FROM (NEW.session_id,NEW.allocation_id,NEW.environment_id,NEW.workstation_id,NEW.operation_id)) THEN RAISE EXCEPTION 'Task context differs from generation batch' USING ERRCODE='23514', CONSTRAINT='ck_task_batch_context'; END IF; RETURN NEW; END; $$''',
    '''CREATE TRIGGER check_task_batch_context BEFORE INSERT OR UPDATE OF batch_id,session_id,allocation_id,environment_id,workstation_id,operation_id ON "drop".task FOR EACH ROW EXECUTE FUNCTION "drop".check_task_batch_context()''',
    '''CREATE OR REPLACE FUNCTION "drop".prevent_batch_context_change() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN
    IF (OLD.session_id,OLD.allocation_id,OLD.environment_id,OLD.workstation_id,OLD.operation_id) IS DISTINCT FROM (NEW.session_id,NEW.allocation_id,NEW.environment_id,NEW.workstation_id,NEW.operation_id) THEN RAISE EXCEPTION 'Generation batch context is immutable' USING ERRCODE='23514', CONSTRAINT='ck_batch_context_immutable'; END IF; RETURN NEW; END; $$''',
    '''CREATE TRIGGER prevent_batch_context_change BEFORE UPDATE OF session_id,allocation_id,environment_id,workstation_id,operation_id ON "drop".generation_batch FOR EACH ROW EXECUTE FUNCTION "drop".prevent_batch_context_change()''',
    '''REVOKE ALL ON "drop".gripper_allocation FROM PUBLIC''']
    for statement in statements: op.execute(statement)

def downgrade():
    raise RuntimeError('Restore verified backup instead of collapsing independent task IDs')
