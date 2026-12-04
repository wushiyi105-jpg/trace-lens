import os

from alembic import context
from sqlalchemy import create_engine
from trace_lens.adapters.db import Base

config = context.config
url = os.environ.get('TRACE_LENS_DB_URL') or config.get_main_option('sqlalchemy.url')
if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
