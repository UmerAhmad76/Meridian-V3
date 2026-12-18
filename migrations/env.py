from alembic import context

from meridian.accounts import Base, orm

with orm.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
