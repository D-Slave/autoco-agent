"""되돌림 반복(설계 P1 3장): 단계 회차·되돌림 입력·갈래 건너뜀, 실행의 되돌림 사용 횟수

- `steps.iteration`(0부터)과 `(run_id, node_id, iteration)` 고유 색인. 기존 단계는 모두 0회차.
- `steps.loop_inputs_json`: 반복 구간 도착 단계가 받은 되돌림 입력.
- `steps.skipped_branch`: 채우지 않은 갈래 때문에 건너뛴 단계.
- `runs.loops_json`: 되돌림 연결별 쓴 횟수.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("steps") as batch:
        batch.add_column(sa.Column("iteration", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("loop_inputs_json", sa.Text(), nullable=True))
        batch.add_column(sa.Column("skipped_branch", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ux_steps_run_node_iteration", "steps", ["run_id", "node_id", "iteration"], unique=True)
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("loops_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("loops_json")
    op.drop_index("ux_steps_run_node_iteration", table_name="steps")
    with op.batch_alter_table("steps") as batch:
        batch.drop_column("skipped_branch")
        batch.drop_column("loop_inputs_json")
        batch.drop_column("iteration")
