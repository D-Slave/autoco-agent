"""라벨 트리거 저장소: 켜진 흐름, 처리한 라벨 이벤트(설계 P1 7.1)."""

from __future__ import annotations

from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from autoco_agent.db.flows import new_id
from autoco_agent.db.models import FlowRow, TriggerEventRow, utcnow


def active_flows(db: Engine) -> list[FlowRow]:
    with Session(db) as session:
        return list(session.exec(select(FlowRow).where(col(FlowRow.active).is_(True))))


def set_active(db: Engine, flow_id: str, active: bool) -> FlowRow | None:
    """켜면 켠 시각을 새로 적는다(그 뒤의 라벨 이벤트만 실행). 끄면 시각은 그대로 둔다."""
    with Session(db) as session:
        row = session.get(FlowRow, flow_id)
        if row is None:
            return None
        if active and not row.active:
            row.activated_at = utcnow()
        row.active = active
        session.add(row)
        session.commit()
        session.refresh(row)
        return row


def event_seen(db: Engine, flow_id: str, repo: str, issue: int, event_id: int) -> bool:
    statement = select(TriggerEventRow.id).where(
        col(TriggerEventRow.flow_id) == flow_id,
        col(TriggerEventRow.repo) == repo,
        col(TriggerEventRow.issue) == issue,
        col(TriggerEventRow.event_id) == event_id,
    )
    with Session(db) as session:
        return session.exec(statement).first() is not None


def record_event(
    db: Engine, flow_id: str, repo: str, issue: int, event_id: int, actor: str, outcome: str
) -> str | None:
    """처음 보는 이벤트면 기록하고 id. 이미 있으면(고유 색인) None."""
    row = TriggerEventRow(
        id=new_id(), flow_id=flow_id, repo=repo, issue=issue, event_id=event_id, actor=actor, outcome=outcome
    )
    with Session(db) as session:
        session.add(row)
        try:
            session.commit()
        except IntegrityError:
            return None
        return row.id


def finish_event(db: Engine, event_row_id: str, outcome: str, run_id: str | None) -> None:
    with Session(db) as session:
        row = session.get(TriggerEventRow, event_row_id)
        if row is None:
            return
        row.outcome = outcome
        row.run_id = run_id
        session.add(row)
        session.commit()


def events_of(db: Engine, flow_id: str) -> list[TriggerEventRow]:
    with Session(db) as session:
        statement = select(TriggerEventRow).where(col(TriggerEventRow.flow_id) == flow_id)
        return list(session.exec(statement.order_by(col(TriggerEventRow.created_at))))
