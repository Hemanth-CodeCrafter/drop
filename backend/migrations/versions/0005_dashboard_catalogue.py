"""Site-specific catalogue bindings and initial tracker sites."""
from alembic import op
revision='0005_dashboard_catalogue'
down_revision='0004_completion_identity'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('CREATE TABLE "drop".site_environment (environment_id uuid PRIMARY KEY REFERENCES "drop".environment(id), site_id uuid NOT NULL REFERENCES "drop".site(id))')
    op.execute('CREATE TABLE "drop".site_shift (shift_id uuid PRIMARY KEY REFERENCES "drop".shift(id), site_id uuid NOT NULL REFERENCES "drop".site(id))')
    op.execute('CREATE INDEX ix_site_environment_site ON "drop".site_environment(site_id)')
    op.execute('CREATE INDEX ix_site_shift_site ON "drop".site_shift(site_id)')
    op.execute('CREATE UNIQUE INDEX uq_site_normalized_name ON "drop".site(lower(btrim(name)))')
    op.execute('''INSERT INTO "drop".site(id,name) SELECT gen_random_uuid(),name FROM (VALUES ('Site-1(BNB)'),('Site-2(Cafe/Restraunt)'),('Factory(Paragon)')) AS v(name) ON CONFLICT DO NOTHING''')
    op.execute('REVOKE ALL ON "drop".site_environment, "drop".site_shift FROM PUBLIC')

def downgrade():
    raise RuntimeError('Restore a verified backup rather than discarding site configuration')
