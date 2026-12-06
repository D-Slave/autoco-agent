"""SQLModel 테이블. 스키마 변경은 Alembic 마이그레이션(`db/migrations/versions`)과 함께 바꾼다."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Column, Index, Text
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class FlowRow(SQLModel, table=True):
    __tablename__ = "flows"

    id: str = Field(primary_key=True, max_length=32)
    name: str = Field(max_length=200)
    version: int = 1
    graph_json: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class RunRow(SQLModel, table=True):
    __tablename__ = "runs"

    id: str = Field(primary_key=True, max_length=32)
    flow_id: str = Field(index=True, max_length=32)
    flow_name: str = Field(max_length=200)
    flow_version: int
    # 시작 때 고정한 그래프 사본(흐름을 고쳐도 진행 중 실행은 그대로)
    graph_json: str = Field(sa_column=Column(Text, nullable=False))
    inputs_json: str = Field(sa_column=Column(Text, nullable=False))
    status: str = Field(index=True, max_length=20)
    cancel_requested: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    work_dir_removed: bool = False


class StepRow(SQLModel, table=True):
    __tablename__ = "steps"

    id: str = Field(primary_key=True, max_length=32)
    run_id: str = Field(index=True, max_length=32)
    node_id: str = Field(max_length=64)
    node_type: str = Field(max_length=100)
    type_version: int
    position: int
    status: str = Field(max_length=20)
    attempt: int = 0
    error_code: str | None = Field(default=None, max_length=40)
    error_detail: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    outputs_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    usage_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    wait_message: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    decision: str | None = Field(default=None, max_length=20)
    decision_note: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # 지금 돌고 있는 자식 프로세스 그룹 목록(JSON: [{"pgid", "exe", "startedAt"}]). 갑자기 죽은 뒤 복구 때 멈춘다
    processes_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    started_at: datetime | None = None
    finished_at: datetime | None = None


class RunEventRow(SQLModel, table=True):
    __tablename__ = "run_events"
    __table_args__ = (Index("ix_run_events_step_id_kind", "step_id", "kind"),)

    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(index=True, max_length=32)
    step_id: str | None = Field(default=None, max_length=32)
    kind: str = Field(max_length=20)
    data_json: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(default_factory=utcnow)


class MetaRow(SQLModel, table=True):
    __tablename__ = "meta"

    key: str = Field(primary_key=True, max_length=64)
    value: str = Field(max_length=200)
