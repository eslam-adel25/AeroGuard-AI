from pathlib import Path
import sys

from alembic import context
from sqlalchemy import engine_from_config, pool


backend_path = str(Path(__file__).resolve().parent.parent / "backend")
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from app.migrations.profile_config import configure_migration_context
from app.core.runtime_profile import RuntimeProfile
from app.models.central import CentralBase


config = context.config
target_metadata = CentralBase.metadata


def run_migrations_offline() -> None:
    url, version_table = configure_migration_context(
        config, RuntimeProfile.CENTRAL
    )
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table=version_table,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url, version_table = configure_migration_context(
        config, RuntimeProfile.CENTRAL
    )
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = url
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table=version_table,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
