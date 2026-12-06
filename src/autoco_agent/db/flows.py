"""흐름 저장소 함수."""

from __future__ import annotations

import json
import uuid

from sqlalchemy import Engine
from sqlmodel import Session, col, select, update

from autoco_agent.core.graph import Graph
from autoco_agent.db.models import FlowRow, utcnow


class VersionConflict(Exception):
    def __init__(self, current: int) -> None:
        super().__init__("version conflict")
        self.current = current


def new_id() -> str:
    return uuid.uuid4().hex


def graph_of(row: FlowRow) -> Graph:
    return Graph.model_validate(json.loads(row.graph_json))


def list_flows(db: Engine) -> list[FlowRow]:
    with Session(db) as session:
        return list(session.exec(select(FlowRow).order_by(col(FlowRow.updated_at).desc())))


def get_flow(db: Engine, flow_id: str) -> FlowRow | None:
    with Session(db) as session:
        return session.get(FlowRow, flow_id)


def create_flow(db: Engine, name: str, graph: Graph, imported: bool = False) -> FlowRow:
    row = FlowRow(
        id=new_id(), name=name, version=1, graph_json=json.dumps(graph.to_json()), imported=imported
    )
    with Session(db) as session:
        session.add(row)
        session.commit()
        session.refresh(row)
        return row


def update_flow(db: Engine, flow_id: str, name: str, graph: Graph, version: int) -> FlowRow | None:
    """버전이 같을 때만 고친다(조건부 UPDATE라 동시에 저장해도 하나만 이긴다)."""
    statement = (
        update(FlowRow)
        .where(col(FlowRow.id) == flow_id, col(FlowRow.version) == version)
        .values(
            name=name,
            graph_json=json.dumps(graph.to_json()),
            version=FlowRow.version + 1,
            updated_at=utcnow(),
            # 가져온 흐름도 한 번 저장하면 사람이 읽어 본 것으로 본다
            imported=False,
        )
    )
    with Session(db) as session:
        changed = session.exec(statement).rowcount
        session.commit()
        row = session.get(FlowRow, flow_id)
        if row is None:
            return None
        if changed == 0:
            raise VersionConflict(row.version)
        return row


def delete_flow(db: Engine, flow_id: str) -> bool:
    with Session(db) as session:
        row = session.get(FlowRow, flow_id)
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True
