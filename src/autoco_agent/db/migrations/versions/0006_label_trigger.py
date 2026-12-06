"""라벨 트리거(설계 P1 7.1): 흐름 켜기, 실행을 시작한 트리거, 처리한 라벨 이벤트

- `flows.active`·`flows.activated_at`: 켜진 라벨 트리거 흐름. 켠 시각 이후의 라벨 이벤트만 실행한다.
- `flows.imported`: 가져온 뒤 아직 저장하지 않은 흐름(태스크 5가 쓴다).
- `runs.trigger_json`: 라벨 트리거로 시작했으면 `{"kind": "label", "label": ..., "actor": ...}`.
- `trigger_events`: 처리한 라벨 이벤트. `(flow_id, repo, issue, event_id)` 고유라 같은 이벤트로 두 번 실행하지 않는다.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("flows") as batch:
        batch.add_column(sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("activated_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("imported", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("trigger_json", sa.Text(), nullable=True))
    op.create_table(
        "trigger_events",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("flow_id", sa.String(32), nullable=False),
        sa.Column("repo", sa.String(140), nullable=False),
        sa.Column("issue", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.BigInteger(), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("run_id", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ux_trigger_events_event", "trigger_events", ["flow_id", "repo", "issue", "event_id"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ux_trigger_events_event", table_name="trigger_events")
    op.drop_table("trigger_events")
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("trigger_json")
    with op.batch_alter_table("flows") as batch:
        batch.drop_column("imported")
        batch.drop_column("activated_at")
        batch.drop_column("active")
