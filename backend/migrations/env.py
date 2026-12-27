"""Always run migrations on a live PostgreSQL connection."""

from alembic import context

config = context.config


def migrate(engine):
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()


if "engine" in config.attributes:
    migrate(config.attributes["engine"])
else:
    from app.db.base import configured_engine

    engine = configured_engine()
    try:
        migrate(engine)
    finally:
        engine.dispose()
