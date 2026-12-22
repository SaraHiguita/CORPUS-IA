"""Alembic environment. Always connects as the migrator account over TLS.

Target database: main by default; ``alembic -x db=test upgrade head`` for the test database.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.db.session import build_url, tls_connect_args
from app.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url():
    s = get_settings()
    db = s.mysql_test_database if context.get_x_argument(as_dictionary=True).get("db") == "test" else s.mysql_database
    return build_url(s, "migrator", db), tls_connect_args(s)


def run_migrations_offline() -> None:
    url, _ = _url()
    context.configure(url=url.render_as_string(hide_password=True), target_metadata=target_metadata,
                      literal_binds=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url, connect_args = _url()
    engine = create_engine(url, connect_args=connect_args, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
