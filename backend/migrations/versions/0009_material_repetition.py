"""Opt-in repeated material combinations; keep legacy signatures and material uniqueness."""
from alembic import op
revision='0009_material_repetition'
down_revision='0008_shift_handover'
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""ALTER TABLE "drop".operation ADD COLUMN allow_repeated_materials boolean NOT NULL DEFAULT false, ADD CONSTRAINT ck_operation_repetition CHECK (NOT allow_repeated_materials OR (pattern='group' AND group_size IS NOT NULL AND group_size IN (2,3)))""")
    op.execute("""ALTER TABLE "drop".task_material ADD COLUMN quantity integer NOT NULL DEFAULT 1, ADD CONSTRAINT ck_task_material_quantity CHECK (quantity BETWEEN 1 AND 3 AND (quantity=1 OR role_key IS NULL))""")

def downgrade():
    raise RuntimeError('Restore a verified backup; repeated material quantities cannot be discarded safely')
