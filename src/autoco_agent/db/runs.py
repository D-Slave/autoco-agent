"""실행·단계·실행 이벤트 저장소 함수."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, and_, func, or_
from sqlmodel import Session, col, select

from autoco_agent.core.graph import Graph
from autoco_agent.core.run_state import TERMINAL_RUN, RunStatus, StepStatus
from autoco_agent.core.skills import FrozenSkill
from autoco_agent.db.flows import new_id
from autoco_agent.db.models import RunEventRow, RunRow, StepRow
from autoco_agent.db.skills import run_skill_rows

ACTIVE_RUN = (RunStatus.QUEUED.value, RunStatus.RUNNING.value, RunStatus.WAITING_HUMAN.value)


def create_run(
    db: Engine,
    flow_id: str,
    flow_name: str,
    flow_version: int,
    graph: Graph,
    inputs: dict[str, Any],
    skills: dict[str, list[FrozenSkill]] | None = None,
    trigger: dict[str, Any] | None = None,
) -> tuple[RunRow, list[StepRow]]:
    """실행·단계와 (있으면) 고정한 스킬 사본을 한 트랜잭션으로 넣는다."""
    run = RunRow(
        id=new_id(),
        flow_id=flow_id,
        flow_name=flow_name,
        flow_version=flow_version,
        graph_json=json.dumps(graph.to_json()),
        inputs_json=json.dumps(inputs),
        status=RunStatus.QUEUED.value,
        trigger_json=json.dumps(trigger, ensure_ascii=False) if trigger else None,
    )
    steps = [
        StepRow(
            id=new_id(),
            run_id=run.id,
            node_id=node.id,
            node_type=node.type,
            type_version=node.type_version,
            position=index,
            status=StepStatus.PENDING.value,
        )
        for index, node in enumerate(graph.nodes)
    ]
    frozen = [
        row for node_id, items in (skills or {}).items() for row in run_skill_rows(run.id, node_id, items)
    ]
    with Session(db, expire_on_commit=False) as session:
        session.add(run)
        session.add_all(steps)
        session.add_all(frozen)
        session.commit()
    return run, steps


def get_run(db: Engine, run_id: str) -> RunRow | None:
    with Session(db) as session:
        return session.get(RunRow, run_id)


def list_runs(
    db: Engine,
    flow_id: str | None,
    status: str | None,
    limit: int,
    *,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    before: tuple[datetime, str] | None = None,
) -> list[RunRow]:
    """최근 것부터(만든 시각, 같으면 id 역순). `before`는 앞 쪽 마지막 실행의 (만든 시각, id)."""
    statement = select(RunRow)
    if flow_id:
        statement = statement.where(col(RunRow.flow_id) == flow_id)
    if status:
        statement = statement.where(col(RunRow.status) == status)
    if created_from is not None:
        statement = statement.where(col(RunRow.created_at) >= _utc(created_from))
    if created_to is not None:
        statement = statement.where(col(RunRow.created_at) <= _utc(created_to))
    if before is not None:
        at, run_id = _utc(before[0]), before[1]
        statement = statement.where(
            or_(col(RunRow.created_at) < at, and_(col(RunRow.created_at) == at, col(RunRow.id) < run_id))
        )
    statement = statement.order_by(col(RunRow.created_at).desc(), col(RunRow.id).desc()).limit(limit)
    with Session(db) as session:
        return list(session.exec(statement))


def _utc(value: datetime) -> datetime:
    """시각 칸은 시간대가 있어야 한다(없는 값은 UTC로 본다)."""
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def active_runs(db: Engine) -> list[RunRow]:
    statement = select(RunRow).where(col(RunRow.status).in_(ACTIVE_RUN)).order_by(col(RunRow.created_at))
    with Session(db) as session:
        return list(session.exec(statement))


def steps_of(db: Engine, run_id: str) -> list[StepRow]:
    """실행의 모든 단계(지난 회차 포함), 그래프 순서 → 회차 순."""
    statement = (
        select(StepRow)
        .where(col(StepRow.run_id) == run_id)
        .order_by(col(StepRow.position), col(StepRow.iteration))
    )
    with Session(db) as session:
        return list(session.exec(statement))


def latest_steps(steps: list[StepRow]) -> list[StepRow]:
    """노드마다 가장 큰 회차 단계만(그래프 순서)."""
    latest: dict[str, StepRow] = {}
    for step in steps:
        if step.node_id not in latest or step.iteration > latest[step.node_id].iteration:
            latest[step.node_id] = step
    return sorted(latest.values(), key=lambda s: s.position)


def current_steps(db: Engine, run_id: str) -> list[StepRow]:
    return latest_steps(steps_of(db, run_id))


def start_iteration(
    db: Engine,
    run_id: str,
    body: list[StepRow],
    loop_inputs: dict[str, dict[str, Any]],
    loops: dict[str, int],
) -> list[StepRow]:
    """반복 구간 단계들의 새 회차(PENDING)를 만들고 실행의 되돌림 횟수를 적는다(한 트랜잭션)."""
    created = [
        StepRow(
            id=new_id(),
            run_id=run_id,
            node_id=step.node_id,
            node_type=step.node_type,
            type_version=step.type_version,
            position=step.position,
            iteration=step.iteration + 1,
            status=StepStatus.PENDING.value,
            loop_inputs_json=(
                json.dumps(loop_inputs[step.node_id], ensure_ascii=False)
                if step.node_id in loop_inputs
                else None
            ),
        )
        for step in body
    ]
    with Session(db, expire_on_commit=False) as session:
        run = session.get(RunRow, run_id)
        if run is None:
            raise LookupError("run not found")
        run.loops_json = json.dumps(loops)
        session.add(run)
        session.add_all(created)
        session.commit()
    return created


def get_step(db: Engine, step_id: str) -> StepRow | None:
    with Session(db) as session:
        return session.get(StepRow, step_id)


def update_step(db: Engine, step_id: str, **fields: Any) -> StepRow:
    with Session(db, expire_on_commit=False) as session:
        step = session.get(StepRow, step_id)
        if step is None:
            raise LookupError("step not found")
        for name, value in fields.items():
            setattr(step, name, value)
        session.add(step)
        session.commit()
        return step


def update_run(db: Engine, run_id: str, **fields: Any) -> RunRow:
    with Session(db, expire_on_commit=False) as session:
        run = session.get(RunRow, run_id)
        if run is None:
            raise LookupError("run not found")
        for name, value in fields.items():
            setattr(run, name, value)
        session.add(run)
        session.commit()
        return run


def add_event(db: Engine, run_id: str, step_id: str | None, kind: str, data: dict[str, Any]) -> RunEventRow:
    row = RunEventRow(
        run_id=run_id, step_id=step_id, kind=kind, data_json=json.dumps(data, ensure_ascii=False)
    )
    with Session(db, expire_on_commit=False) as session:
        session.add(row)
        session.commit()
        return row


def events_after(db: Engine, run_id: str, after_id: int, limit: int = 500) -> list[RunEventRow]:
    statement = (
        select(RunEventRow)
        .where(col(RunEventRow.run_id) == run_id, col(RunEventRow.id) > after_id)
        .order_by(col(RunEventRow.id))
        .limit(limit)
    )
    with Session(db) as session:
        return list(session.exec(statement))


def count_step_logs(db: Engine, step_id: str) -> int:
    statement = select(func.count()).where(
        col(RunEventRow.step_id) == step_id, col(RunEventRow.kind) == "log"
    )
    with Session(db) as session:
        return int(session.exec(statement).one())


def finished_before(db: Engine, cutoff: datetime) -> list[RunRow]:
    terminal = [s.value for s in TERMINAL_RUN]
    statement = select(RunRow).where(
        col(RunRow.status).in_(terminal),
        col(RunRow.finished_at) < cutoff,
        col(RunRow.work_dir_removed).is_(False),
    )
    with Session(db) as session:
        return list(session.exec(statement))


def runs_with_node_type(db: Engine, node_type: str, limit: int) -> list[RunRow]:
    """그 종류의 단계가 있는 실행(만든 시각 최근 순)."""
    having = select(StepRow.run_id).where(col(StepRow.node_type) == node_type)
    statement = (
        select(RunRow).where(col(RunRow.id).in_(having)).order_by(col(RunRow.created_at).desc()).limit(limit)
    )
    with Session(db) as session:
        return list(session.exec(statement))


def steps_of_runs(db: Engine, run_ids: list[str]) -> dict[str, list[StepRow]]:
    if not run_ids:
        return {}
    statement = (
        select(StepRow)
        .where(col(StepRow.run_id).in_(run_ids))
        .order_by(col(StepRow.position), col(StepRow.iteration))
    )
    grouped: dict[str, list[StepRow]] = {run_id: [] for run_id in run_ids}
    with Session(db) as session:
        for step in session.exec(statement):
            grouped[step.run_id].append(step)
    return grouped


def runs_for_repo(db: Engine, repo: str, limit: int) -> list[RunRow]:
    """실행 입력의 레포가 그 레포인 실행(대소문자 무시, 만든 시각 최근 순)."""
    target = func.lower(func.json_extract(RunRow.inputs_json, "$.repo"))
    statement = (
        select(RunRow).where(target == repo.lower()).order_by(col(RunRow.created_at).desc()).limit(limit)
    )
    with Session(db) as session:
        return list(session.exec(statement))
