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
    assert {"skills", "skill_files", "skill_sources", "settings", "run_skills"} <= tables
    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0003"
    engine.dispose()


def test_step_log_count_uses_index(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "data.db")
    migrate(engine)
    assert "ix_run_events_step_id_kind" in {i["name"] for i in inspect(engine).get_indexes("run_events")}
    assert "processes_json" in {c["name"] for c in inspect(engine).get_columns("steps")}
    with engine.connect() as connection:
        plan = connection.execute(
            text("EXPLAIN QUERY PLAN SELECT count(*) FROM run_events WHERE step_id = 'x' AND kind = 'log'")
        ).fetchall()
    assert any("ix_run_events_step_id_kind" in str(row) for row in plan), plan
    engine.dispose()
