from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from autoco_agent.db.engine import MIGRATIONS_DIR, create_db_engine, migrate


def test_migrations_create_tables_in_wal_mode(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "data.db")
    migrate(engine)
    migrate(engine)  # 두 번 불러도 그대로
    tables = set(inspect(engine).get_table_names())
    assert {"flows", "runs", "steps", "run_events", "meta", "alembic_version"} <= tables
    assert {"skills", "skill_files", "skill_sources", "settings", "run_skills", "trigger_events"} <= tables
    assert {"notifications_sent", "repos"} <= tables
    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0009"
    assert "stages_json" in {c["name"] for c in inspect(engine).get_columns("flows")}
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


def _insert_skill(connection: object, skill_id: str, key: str | None, created: str) -> None:
    connection.execute(  # type: ignore[attr-defined]
        text(
            "INSERT INTO skills (id, name, description, source_kind, source_json, source_key, stages_json,"
            " trusted_stages_json, content_hash, enabled, version, created_at, updated_at)"
            " VALUES (:id, :id, '', 'GITHUB', '{}', :key, '[]', '[]', 'h', 1, 1, :at, :at)"
        ),
        {"id": skill_id, "key": key, "at": created},
    )
    connection.execute(  # type: ignore[attr-defined]
        text("INSERT INTO skill_files (skill_id, path, content, size) VALUES (:id, 'SKILL.md', 'x', 1)"),
        {"id": skill_id},
    )


def test_source_key_becomes_unique_keeping_the_oldest(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "data.db")
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0003")
        _insert_skill(connection, "newer", "GITHUB:o/r:a", "2026-12-06 10:00:00")
        _insert_skill(connection, "older", "GITHUB:o/r:a", "2026-12-06 09:00:00")
        _insert_skill(connection, "other", "GITHUB:o/r:b", "2026-12-06 11:00:00")
        _insert_skill(connection, "upload1", None, "2026-12-06 12:00:00")
        _insert_skill(connection, "upload2", None, "2026-12-06 12:00:00")
    migrate(engine)
    with engine.connect() as connection:
        ids = {row[0] for row in connection.execute(text("SELECT id FROM skills"))}
        files = {row[0] for row in connection.execute(text("SELECT skill_id FROM skill_files"))}
    assert ids == files == {"older", "other", "upload1", "upload2"}
    unique = {i["name"]: i["unique"] for i in inspect(engine).get_indexes("skills")}
    assert unique["ix_skills_source_key"]
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_skill(connection, "again", "GITHUB:o/r:b", "2026-12-07 00:00:00")
    engine.dispose()


def test_checked_repos_setting_moves_into_repos_table(tmp_path: Path) -> None:
    """시작하기가 settings에 적던 "점검한 레포"를 repos 표로 옮긴다(P4 4.1). 순서는 점검 시각으로, 겹침·이상한 값은 뺀다."""
    engine = create_db_engine(tmp_path / "data.db")
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0007")
        connection.execute(
            text(
                "INSERT INTO settings (key, value_json, version, updated_at)"
                " VALUES ('setup.checkedRepos', :v, 1, '2026-12-01 00:00:00')"
            ),
            {"v": '["octo/old", 5, "octo/new", "OCTO/old"]'},
        )
    migrate(engine)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT repo, repo_lower, title, local_path, last_passed FROM repos ORDER BY last_checked_at"
            )
        ).fetchall()
        left = connection.execute(
            text("SELECT count(*) FROM settings WHERE key = 'setup.checkedRepos'")
        ).scalar()
    assert [tuple(r) for r in rows] == [
        ("octo/old", "octo/old", "octo/old", None, 1),
        ("octo/new", "octo/new", "octo/new", None, 1),
    ]
    assert left == 0
    engine.dispose()
