"""단계 로그 수 색인, 단계 자식 프로세스 기록

- `run_events(step_id, kind)` 색인: 단계 시작·복구 때 로그 수를 한 번 셀 때 전체 훑기를 피한다.
- `steps.processes_json`: 단계가 띄운 자식 프로세스 그룹(pgid·실행 파일·시작 시각). 서버가 갑자기 죽은 뒤
  다시 켜질 때 남은 그룹을 찾아 멈추는 데 쓴다.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_run_events_step_id_kind", "run_events", ["step_id", "kind"])
    with op.batch_alter_table("steps") as batch:
        batch.add_column(sa.Column("processes_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("steps") as batch:
        batch.drop_column("processes_json")
    op.drop_index("ix_run_events_step_id_kind", table_name="run_events")
