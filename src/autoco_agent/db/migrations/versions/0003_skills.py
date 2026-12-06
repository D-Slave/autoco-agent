"""스킬 라이브러리: 스킬·스킬 파일·마켓플레이스 레포·설정 키-값·실행 때 고정한 스킬 사본

설계 `docs/specs/2026-12-06-design-page.md` 3장.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skills",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("source_kind", sa.String(20), nullable=False),
        sa.Column("source_json", sa.Text(), nullable=False),
        sa.Column("source_key", sa.String(400), nullable=True),
        sa.Column("license", sa.String(100), nullable=True),
        sa.Column("stages_json", sa.Text(), nullable=False),
        sa.Column("trusted_stages_json", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_skills_source_kind", "skills", ["source_kind"])
    op.create_index("ix_skills_source_key", "skills", ["source_key"])
    op.create_table(
        "skill_files",
        sa.Column(
            "skill_id", sa.String(32), sa.ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("path", sa.String(200), primary_key=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
    )
    op.create_table(
        "skill_sources",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("repo", sa.String(140), nullable=False, unique=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("index_json", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=True),
        sa.Column("fetched_commit", sa.String(40), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value_json", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "run_skills",
        sa.Column("run_id", sa.String(32), primary_key=True),
        sa.Column("node_id", sa.String(64), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("skill_id", sa.String(32), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("source_json", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("files_json", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    for table in ("run_skills", "settings", "skill_sources", "skill_files", "skills"):
        op.drop_table(table)
