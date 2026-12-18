"""단계 블록(설계 `docs/specs/2026-12-18-stage-blocks.md` 2장): `flows.stages_json`

단계 설정으로 만든 흐름은 그 설정(JSON)을 함께 둔다. 그래프는 늘 설정에서 만든 것이 저장된다. 없으면 그래프만 있는 흐름.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-18
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("flows") as batch:
        batch.add_column(sa.Column("stages_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("flows") as batch:
        batch.drop_column("stages_json")
