"""Alembic 실행 환경. 서버 시작 때 `db.engine.migrate`가 프로그램으로 부른다(alembic.ini 없음)."""

from __future__ import annotations

from alembic import context
from sqlalchemy import Connection
from sqlmodel import SQLModel

from autoco_agent.db import models  # noqa: F401  (테이블 등록)

target_metadata = SQLModel.metadata


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError("migrations run only through autoco_agent.db.engine.migrate")
_run(connection)
