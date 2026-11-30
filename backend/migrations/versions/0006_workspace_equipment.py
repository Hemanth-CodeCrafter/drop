"""Protect session numbering and historical equipment when allowing corrections."""
from alembic import op
revision='0006_workspace_equipment'
down_revision='0005_dashboard_catalogue'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('''CREATE FUNCTION "drop".protect_allocation_edit() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
    BEGIN
      IF (OLD.prefix,OLD.umi_left,OLD.umi_right,OLD.trinet,OLD.sd_cards) IS NOT DISTINCT FROM (NEW.prefix,NEW.umi_left,NEW.umi_right,NEW.trinet,NEW.sd_cards) THEN RETURN NEW; END IF;
      IF NOT EXISTS (SELECT 1 FROM "drop".work_session WHERE id=OLD.session_id AND status='open') THEN
        RAISE EXCEPTION 'Equipment is in a closed session' USING ERRCODE='23514', CONSTRAINT='ck_allocation_edit_session';
      END IF;
      IF EXISTS (SELECT 1 FROM "drop".task_selection WHERE allocation_id=OLD.id) OR EXISTS (SELECT 1 FROM "drop".task_attempt a JOIN "drop".task t ON t.id=a.task_id WHERE t.allocation_id=OLD.id AND a.state='in_progress') THEN
        RAISE EXCEPTION 'Equipment is selected or running' USING ERRCODE='23514', CONSTRAINT='ck_allocation_edit_busy';
      END IF;
      IF OLD.prefix IS DISTINCT FROM NEW.prefix AND (OLD.next_task_seq<>1 OR EXISTS (SELECT 1 FROM "drop".task WHERE allocation_id=OLD.id AND first_started_at IS NOT NULL)) THEN
        RAISE EXCEPTION 'Prefix fixed after first execution' USING ERRCODE='23514', CONSTRAINT='ck_allocation_edit_prefix';
      END IF;
      RETURN NEW;
    END; $$''')
    op.execute('''CREATE TRIGGER protect_allocation_edit BEFORE UPDATE OF prefix,umi_left,umi_right,trinet,sd_cards ON "drop".gripper_allocation FOR EACH ROW EXECUTE FUNCTION "drop".protect_allocation_edit()''')

def downgrade():
    raise RuntimeError('Restore a verified backup instead of reverting equipment history safeguards')
