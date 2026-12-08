"""알림(P2 설계 3장): 보낸 알림 기록

- `notifications_sent`: 보낸(보내려 한) 알림. `(run_id, event_key)` 고유라 서버를 다시 켜도 같은 실행·같은 사건은 한 번만 보낸다.
  승인 대기는 기다리는 단계마다 한 번(`waitingHuman:<단계 id>`).
- 알림 설정·마지막 실패·읽은 사건 위치는 이미 있는 `settings` 표(0003)에 둔다. Slack 주소(비밀값)는 DB에 넣지 않는다.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notifications_sent",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.String(32), nullable=False),
        sa.Column("event_key", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ux_notifications_sent_run_event", "notifications_sent", ["run_id", "event_key"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ux_notifications_sent_run_event", table_name="notifications_sent")
    op.drop_table("notifications_sent")
