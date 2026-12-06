"""스킬·스킬 파일·마켓플레이스 레포·설정 키-값·실행 스킬 사본 저장소 함수."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Engine, delete, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select, update

from autoco_agent.core.skills import FrozenSkill, ParsedSkill, SkillFile
from autoco_agent.db.flows import VersionConflict, new_id
from autoco_agent.db.models import (
    RunSkillRow,
    SettingRow,
    SkillFileRow,
    SkillRow,
    SkillSourceRow,
    utcnow,
)

__all__ = ["SourceKeyTaken", "VersionConflict"]


class SourceKeyTaken(Exception):
    """같은 출처 열쇠의 스킬이 그새 생겼다(동시에 두 번 들여오기). 부른 쪽이 그 줄을 업데이트한다."""


def loads_list(raw: str) -> list[str]:
    value = json.loads(raw)
    return [str(v) for v in value] if isinstance(value, list) else []


def source_of(row: SkillRow) -> dict[str, Any]:
    value = json.loads(row.source_json)
    return value if isinstance(value, dict) else {}


# 스킬 ----------------------------------------------------------------------------------
def list_skills(db: Engine) -> list[SkillRow]:
    with Session(db) as session:
        return list(session.exec(select(SkillRow)))


def get_skill(db: Engine, skill_id: str) -> SkillRow | None:
    with Session(db) as session:
        return session.get(SkillRow, skill_id)


def get_skills(db: Engine, skill_ids: Sequence[str]) -> dict[str, SkillRow]:
    if not skill_ids:
        return {}
    with Session(db) as session:
        rows = session.exec(select(SkillRow).where(col(SkillRow.id).in_(list(skill_ids))))
        return {row.id: row for row in rows}


def find_by_source_key(db: Engine, key: str) -> SkillRow | None:
    with Session(db) as session:
        return session.exec(select(SkillRow).where(col(SkillRow.source_key) == key)).first()


def files_of(db: Engine, skill_id: str) -> list[SkillFileRow]:
    statement = (
        select(SkillFileRow).where(col(SkillFileRow.skill_id) == skill_id).order_by(col(SkillFileRow.path))
    )
    with Session(db) as session:
        return list(session.exec(statement))


def file_stats(db: Engine) -> dict[str, tuple[int, int]]:
    """스킬 id → (파일 수, 합계 바이트)."""
    stats: dict[str, tuple[int, int]] = {}
    with Session(db) as session:
        for skill_id, size in session.exec(select(SkillFileRow.skill_id, SkillFileRow.size)):
            count, total = stats.get(skill_id, (0, 0))
            stats[skill_id] = (count + 1, total + size)
    return stats


def _file_rows(skill_id: str, files: Sequence[SkillFile]) -> list[SkillFileRow]:
    return [SkillFileRow(skill_id=skill_id, path=f.path, content=f.content, size=f.size) for f in files]


def create_skill(
    db: Engine,
    parsed: ParsedSkill,
    *,
    source_kind: str,
    source: dict[str, Any],
    source_key: str | None,
    license: str | None,
    stages: Sequence[str],
    skill_id: str | None = None,
) -> SkillRow:
    row = SkillRow(
        id=skill_id or new_id(),
        name=parsed.name,
        description=parsed.description,
        source_kind=source_kind,
        source_json=json.dumps(source, ensure_ascii=False),
        source_key=source_key,
        license=license,
        stages_json=json.dumps(list(stages)),
        trusted_stages_json="[]",
        content_hash=parsed.content_hash,
    )
    with Session(db, expire_on_commit=False) as session:
        session.add(row)
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            if source_key is not None and find_by_source_key(db, source_key) is not None:
                raise SourceKeyTaken(source_key) from None
            raise
        session.add_all(_file_rows(row.id, parsed.files))
        session.commit()
    return row


def replace_content(
    db: Engine,
    skill_id: str,
    parsed: ParsedSkill,
    source: dict[str, Any],
    license: str | None,
    source_kind: str | None = None,
) -> SkillRow | None:
    """내용을 바꾼다(업데이트·다시 가져오기). 내용이 바뀌었으니 쓰기 단계 신뢰는 다시 끈다(설계 7장)."""
    with Session(db, expire_on_commit=False) as session:
        row = session.get(SkillRow, skill_id)
        if row is None:
            return None
        row.name = parsed.name
        row.description = parsed.description
        row.source_json = json.dumps(source, ensure_ascii=False)
        if source_kind is not None:
            row.source_kind = source_kind
        row.license = license
        row.content_hash = parsed.content_hash
        row.trusted_stages_json = "[]"
        row.version += 1
        row.updated_at = utcnow()
        session.add(row)
        session.exec(delete(SkillFileRow).where(col(SkillFileRow.skill_id) == skill_id))
        session.add_all(_file_rows(skill_id, parsed.files))
        session.commit()
        return row


def patch_skill(db: Engine, skill_id: str, version: int, fields: dict[str, Any]) -> SkillRow | None:
    """버전이 같을 때만 고친다. fields: enabled, stages_json, trusted_stages_json."""
    statement = (
        update(SkillRow)
        .where(col(SkillRow.id) == skill_id, col(SkillRow.version) == version)
        .values(**fields, version=SkillRow.version + 1, updated_at=utcnow())
    )
    with Session(db) as session:
        changed = session.exec(statement).rowcount
        session.commit()
        row = session.get(SkillRow, skill_id)
        if row is None:
            return None
        if changed == 0:
            raise VersionConflict(row.version)
        return row


def delete_skill(db: Engine, skill_id: str) -> bool:
    with Session(db) as session:
        row = session.get(SkillRow, skill_id)
        if row is None:
            return False
        session.exec(delete(SkillFileRow).where(col(SkillFileRow.skill_id) == skill_id))
        session.delete(row)
        session.commit()
        return True


def frozen_of(row: SkillRow, files: Sequence[SkillFileRow]) -> FrozenSkill:
    return FrozenSkill(
        skill_id=row.id,
        name=row.name,
        source_kind=row.source_kind,
        source=source_of(row),
        content_hash=row.content_hash,
        files=tuple(SkillFile(f.path, f.content) for f in files),
    )


# 마켓플레이스 레포 -------------------------------------------------------------------------
def list_sources(db: Engine) -> list[SkillSourceRow]:
    with Session(db) as session:
        return list(session.exec(select(SkillSourceRow).order_by(col(SkillSourceRow.created_at))))


def get_source(db: Engine, source_id: str) -> SkillSourceRow | None:
    with Session(db) as session:
        return session.get(SkillSourceRow, source_id)


def source_by_repo(db: Engine, repo: str) -> SkillSourceRow | None:
    with Session(db) as session:
        # GitHub 레포 이름은 대소문자를 가리지 않는다
        statement = select(SkillSourceRow).where(func.lower(col(SkillSourceRow.repo)) == repo.lower())
        return session.exec(statement).first()


def save_source(
    db: Engine, repo: str, name: str, index: dict[str, Any], commit: str, source_id: str | None = None
) -> SkillSourceRow:
    with Session(db, expire_on_commit=False) as session:
        row = session.get(SkillSourceRow, source_id) if source_id else None
        if row is None:
            row = SkillSourceRow(id=new_id(), repo=repo, index_json="{}")
        row.name = name
        row.index_json = json.dumps(index, ensure_ascii=False)
        row.fetched_at = utcnow()
        row.fetched_commit = commit
        session.add(row)
        session.commit()
        return row


def delete_source(db: Engine, source_id: str) -> bool:
    with Session(db) as session:
        row = session.get(SkillSourceRow, source_id)
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True


# 설정 키-값 --------------------------------------------------------------------------------
def get_setting(db: Engine, key: str) -> tuple[Any, int]:
    """(값, 버전). 없으면 (None, 0)."""
    with Session(db) as session:
        row = session.get(SettingRow, key)
        if row is None:
            return None, 0
        return json.loads(row.value_json), row.version


def put_setting(db: Engine, key: str, value: Any, version: int) -> int:
    """버전이 같을 때만 저장하고 새 버전을 돌려준다(처음은 version 0)."""
    raw = json.dumps(value, ensure_ascii=False)
    with Session(db) as session:
        if version == 0:
            if session.get(SettingRow, key) is None:
                session.add(SettingRow(key=key, value_json=raw, version=1))
                session.commit()
                return 1
        else:
            statement = (
                update(SettingRow)
                .where(col(SettingRow.key) == key, col(SettingRow.version) == version)
                .values(value_json=raw, version=SettingRow.version + 1, updated_at=utcnow())
            )
            if session.exec(statement).rowcount:
                session.commit()
                return version + 1
        current = session.get(SettingRow, key)
        raise VersionConflict(current.version if current else 0)


# 실행 스킬 사본 ------------------------------------------------------------------------------
def run_skill_rows(run_id: str, node_id: str, skills: Sequence[FrozenSkill]) -> list[RunSkillRow]:
    return [
        RunSkillRow(
            run_id=run_id,
            node_id=node_id,
            position=index,
            skill_id=skill.skill_id,
            name=skill.name,
            source_json=json.dumps({"kind": skill.source_kind, **skill.source}, ensure_ascii=False),
            content_hash=skill.content_hash,
            files_json=json.dumps([[f.path, f.content] for f in skill.files], ensure_ascii=False),
        )
        for index, skill in enumerate(skills)
    ]


def run_skills_of(db: Engine, run_ids: Sequence[str], node_id: str | None = None) -> list[RunSkillRow]:
    if not run_ids:
        return []
    statement = select(RunSkillRow).where(col(RunSkillRow.run_id).in_(list(run_ids)))
    if node_id is not None:
        statement = statement.where(col(RunSkillRow.node_id) == node_id)
    statement = statement.order_by(
        col(RunSkillRow.run_id), col(RunSkillRow.node_id), col(RunSkillRow.position)
    )
    with Session(db) as session:
        return list(session.exec(statement))


def frozen_from_run(row: RunSkillRow) -> FrozenSkill:
    source = json.loads(row.source_json)
    source = source if isinstance(source, dict) else {}
    kind = str(source.pop("kind", "UPLOAD"))
    raw_files = json.loads(row.files_json)
    files = tuple(
        SkillFile(str(item[0]), str(item[1]))
        for item in (raw_files if isinstance(raw_files, list) else [])
        if isinstance(item, list) and len(item) == 2
    )
    return FrozenSkill(
        skill_id=row.skill_id,
        name=row.name,
        source_kind=kind,
        source=source,
        content_hash=row.content_hash,
        files=files,
    )
