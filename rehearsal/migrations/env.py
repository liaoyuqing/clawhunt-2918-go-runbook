"""Alembic 环境：目标库由 -x env=trial|prod 选择，URL 只从环境变量读取。"""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

_x = context.get_x_argument(as_dictionary=True)
_target = _x.get("env", "trial")
_env_key = {"trial": "CLAW_TRIAL_DB_URL", "prod": "CLAW_PROD_DB_URL"}.get(_target, "CLAW_DB_URL")
_url = os.environ.get(_env_key) or os.environ.get("CLAW_DB_URL")
if not _url:
    raise RuntimeError(f"database url not found for target {_target} ({_env_key})")
os.environ.setdefault("CLAW_DB_URL", _url)

from app.db import Base  # noqa: E402
from app import models  # noqa: E402,F401

config = context.config
config.set_main_option("sqlalchemy.url", _url)
if config.config_file_name:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=_url, target_metadata=target_metadata, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
