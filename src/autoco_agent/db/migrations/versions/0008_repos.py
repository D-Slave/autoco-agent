"""레포 등록(P4 설계 4.1): `repos` 표

- 레포 이름(owner/name)은 대소문자를 가리지 않고 하나만(`repo_lower` 고유).
- `local_path`는 화면에서 고른 내 컴퓨터의 레포 폴더(읽기만, 없을 수 있음).
- 시작하기가 `settings`의 `setup.checkedRepos`에 적어 두던 "점검을 통과한 레포"를 이 표로 옮기고 그 설정은 지운다.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-12
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

CHECKED_KEY = "setup.checkedRepos"


def upgrade() -> None:
    op.create_table(
        "repos",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("repo", sa.String(200), nullable=False),
        sa.Column("repo_lower", sa.String(200), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("local_path", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(), nullable=True),
        sa.Column("last_passed", sa.Boolean(), nullable=True),
        sa.Column("last_check_json", sa.Text(), nullable=True),
    )
    op.create_index("ux_repos_repo_lower", "repos", ["repo_lower"], unique=True)

    connection = op.get_bind()
    raw = connection.execute(
        sa.text("SELECT value_json FROM settings WHERE key = :key"), {"key": CHECKED_KEY}
    ).scalar()
    try:
        checked = json.loads(raw) if raw else []
    except ValueError:
        checked = []
    seen: set[str] = set()
    now = datetime.now(UTC).replace(tzinfo=None)
    for index, repo in enumerate(checked if isinstance(checked, list) else []):
        if not isinstance(repo, str) or not repo or len(repo) > 200 or repo.lower() in seen:
            continue
        seen.add(repo.lower())
        # 점검한 순서를 시각 차이로 남긴다(마지막이 가장 최근)
        at = now - timedelta(seconds=len(checked) - index)
        connection.execute(
            sa.text(
                "INSERT INTO repos (id, repo, repo_lower, title, local_path, created_at,"
                " last_checked_at, last_passed, last_check_json)"
                " VALUES (:id, :repo, :lower, :repo, NULL, :at, :at, 1, NULL)"
            ),
            {"id": uuid.uuid4().hex, "repo": repo, "lower": repo.lower(), "at": at.isoformat(" ")},
        )
    connection.execute(sa.text("DELETE FROM settings WHERE key = :key"), {"key": CHECKED_KEY})


def downgrade() -> None:
    op.drop_index("ux_repos_repo_lower", table_name="repos")
    op.drop_table("repos")
