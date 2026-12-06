from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect, text

from autoco_agent.db.engine import create_db_engine, migrate


def test_migrations_create_tables_in_wal_mode(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "data.db")
    migrate(engine)
    migrate(engine)  # 두 번 불러도 그대로
    tables = set(inspect(engine).get_table_names())
    assert {"flows", "runs", "steps", "run_events", "meta", "alembic_version"} <= tables
    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0001"
    engine.dispose()
