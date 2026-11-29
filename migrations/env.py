from alembic import context

from app.config import Settings
from app.db import Base, database
from app.runtime import RuntimeKeeper, wait_database

config = context.config
settings = Settings()
engine, _ = database(settings.database_url)
keeper = RuntimeKeeper(settings)
keeper.start()
try:
    wait_database(engine)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
finally:
    keeper.close()
    engine.dispose()
