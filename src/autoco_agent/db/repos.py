"""등록한 레포 저장소(설계 P4 4.1)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from autoco_agent.db.flows import new_id
from autoco_agent.db.models import RepoRow, utcnow

MAX_REPOS = 200


class RepoLimit(Exception):
    """레포를 더 등록할 수 없다(`MAX_REPOS`)."""


def list_repos(db: Engine) -> list[RepoRow]:
    """이름 순(대소문자 무시)."""
    with Session(db) as session:
        return list(session.exec(select(RepoRow).order_by(col(RepoRow.repo_lower))))


def get_repo(db: Engine, repo_id: str) -> RepoRow | None:
    with Session(db) as session:
        return session.get(RepoRow, repo_id)


def find_repo(db: Engine, repo: str) -> RepoRow | None:
    with Session(db) as session:
        return session.exec(select(RepoRow).where(col(RepoRow.repo_lower) == repo.lower())).first()


def save_repo(
    db: Engine, repo: str, *, local_path: str | None = None, title: str | None = None
) -> tuple[RepoRow, bool]:
    """없으면 만들고(True), 있으면 로컬 폴더·보일 이름을 넘긴 것만 바꾼다(False)."""
    for _ in range(3):
        with Session(db) as session:
            row = session.exec(select(RepoRow).where(col(RepoRow.repo_lower) == repo.lower())).first()
            created = row is None
            if row is None:
                count = len(session.exec(select(RepoRow.id)).all())
                if count >= MAX_REPOS:
                    raise RepoLimit
                row = RepoRow(id=new_id(), repo=repo, repo_lower=repo.lower(), title=title or repo)
            elif title:
                row.title = title
            if local_path is not None:
                row.local_path = local_path
            session.add(row)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                continue  # 같은 레포를 동시에 넣었다: 다시 찾는다
            session.refresh(row)
            return row, created
    raise RuntimeError(f"repo {repo} kept changing")


def delete_repo(db: Engine, repo_id: str) -> bool:
    with Session(db) as session:
        row = session.get(RepoRow, repo_id)
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True


def record_check(db: Engine, repo_id: str, result: dict[str, Any]) -> RepoRow | None:
    """마지막 점검 결과를 적는다. GitHub에서 알려 준 이름(대소문자)으로 레포 이름도 맞춘다."""
    with Session(db) as session:
        row = session.get(RepoRow, repo_id)
        if row is None:
            return None
        name = result.get("repo")
        if isinstance(name, str) and name.lower() == row.repo_lower and name != row.repo:
            if row.title == row.repo:
                row.title = name
            row.repo = name
        row.last_checked_at = utcnow()
        row.last_passed = bool(result.get("passed"))
        row.last_check_json = json.dumps(result, ensure_ascii=False)
        session.add(row)
        session.commit()
        session.refresh(row)
        return row


def passed_repos(db: Engine, limit: int = 20) -> list[str]:
    """점검을 통과한 레포 이름(오래된 것부터, 마지막이 가장 최근 점검)."""
    statement = (
        select(RepoRow)
        .where(col(RepoRow.last_passed).is_(True))
        .order_by(col(RepoRow.last_checked_at).desc())
        .limit(limit)
    )
    with Session(db) as session:
        return [row.repo for row in reversed(session.exec(statement).all())]
