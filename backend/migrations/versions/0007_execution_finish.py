"""Freeze physical execution time before completion confirmation."""
from alembic import op
revision='0007_execution_finish'
down_revision='0006_workspace_equipment'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('ALTER TABLE "drop".task_attempt ADD COLUMN finished_at TIMESTAMPTZ')
    op.execute('''ALTER TABLE "drop".task_attempt ADD CONSTRAINT ck_task_attempt_finish CHECK (finished_at IS NULL OR (started_at IS NOT NULL AND finished_at >= started_at AND (ended_at IS NULL OR ended_at=finished_at)))''')
    op.execute('''CREATE FUNCTION "drop".protect_attempt_finish() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN
      IF OLD.finished_at IS NOT NULL AND NEW.finished_at IS DISTINCT FROM OLD.finished_at THEN RAISE EXCEPTION 'Finish timestamp is immutable' USING ERRCODE='23514'; END IF;
      IF NEW.allocated_seconds IS DISTINCT FROM OLD.allocated_seconds AND NOT (OLD.state='not_started' AND NEW.state='in_progress') THEN RAISE EXCEPTION 'Timer fixed after Start' USING ERRCODE='23514'; END IF;
      IF OLD.finished_at IS NULL AND NEW.finished_at IS NOT NULL AND NOT (OLD.state='in_progress' AND NEW.state='in_progress') THEN RAISE EXCEPTION 'Finish requires running attempt' USING ERRCODE='23514'; END IF;
      RETURN NEW; END; $$''')
    op.execute('CREATE TRIGGER protect_attempt_finish BEFORE UPDATE ON "drop".task_attempt FOR EACH ROW EXECUTE FUNCTION "drop".protect_attempt_finish()')

def downgrade():
    raise RuntimeError('Restore verified backup instead of removing execution history')
