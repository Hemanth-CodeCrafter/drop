import os
from alembic import context
from sqlalchemy import create_engine
from app.models import metadata
url=os.environ['MIGRATION_DATABASE_URL'] if 'MIGRATION_DATABASE_URL' in os.environ else os.environ['DATABASE_URL']
if context.is_offline_mode():
    context.configure(url=url,target_metadata=metadata,literal_binds=True,dialect_opts={'paramstyle':'named'},include_schemas=True)
    with context.begin_transaction(): context.run_migrations()
else:
    with create_engine(url).connect() as conn:
        context.configure(connection=conn,target_metadata=metadata,include_schemas=True)
        with context.begin_transaction(): context.run_migrations()
