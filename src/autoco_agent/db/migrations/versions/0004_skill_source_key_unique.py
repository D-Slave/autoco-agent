"""스킬 출처 열쇠(`skills.source_key`)를 고유하게

같은 출처를 거의 동시에 두 번 들여오면 "이미 있나" 확인을 둘 다 통과해 같은 스킬이 두 줄 생길 수 있었다.
DB가 막도록 고유 색인으로 바꾼다. 이미 생긴 중복은 가장 먼저 만든 줄만 남기고 지운다
(지난 실행은 `run_skills`에 사본이 있어 영향 없음). 열쇠가 없는(NULL) 스킬은 여럿이어도 된다.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_DUPLICATES = """
    SELECT id FROM skills AS s
    WHERE s.source_key IS NOT NULL
      AND EXISTS (
        SELECT 1 FROM skills AS k
        WHERE k.source_key = s.source_key
          AND (k.created_at < s.created_at OR (k.created_at = s.created_at AND k.id < s.id))
      )
"""


def upgrade() -> None:
    connection = op.get_bind()
    duplicates = [row[0] for row in connection.execute(sa.text(_DUPLICATES))]
    for skill_id in duplicates:
        connection.execute(sa.text("DELETE FROM skill_files WHERE skill_id = :id"), {"id": skill_id})
        connection.execute(sa.text("DELETE FROM skills WHERE id = :id"), {"id": skill_id})
    op.drop_index("ix_skills_source_key", table_name="skills")
    op.create_index("ix_skills_source_key", "skills", ["source_key"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_skills_source_key", table_name="skills")
    op.create_index("ix_skills_source_key", "skills", ["source_key"])
