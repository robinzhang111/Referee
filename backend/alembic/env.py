from alembic import context

from app.config import Settings
from app.db.base import Base
from app.db import models  # Register all tables for autogenerate/check.
from app.db.session import create_db_engine


def run_migrations(connection):
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    run_migrations(connection)
else:
    settings = Settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_db_engine(settings.db_path)
    try:
        with engine.begin() as connection:
            run_migrations(connection)
    finally:
        engine.dispose()
