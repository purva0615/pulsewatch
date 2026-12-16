from alembic import context
from pulsewatch.config import Config
from pulsewatch.db import DB
from pulsewatch.schema import m
if context.is_offline_mode():
    context.configure(url=Config.load().db_url,target_metadata=m,literal_binds=True)
    with context.begin_transaction(): context.run_migrations()
else:
    db=DB(Config.load().db_url)
    with db.engine.connect() as c:
        context.configure(connection=c,target_metadata=m,render_as_batch=db.sqlite)
        with context.begin_transaction(): context.run_migrations()
