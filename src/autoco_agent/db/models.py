"""SQLModel 테이블. 스키마 변경은 Alembic 마이그레이션(`db/migrations/versions`)과 함께 바꾼다."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import BigInteger, Column, Index, Text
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
    # 라벨 트리거 흐름이 켜져 있는지. 켠 시각 이후의 라벨 이벤트만 실행한다
    active: bool = False
    activated_at: datetime | None = None
    # 가져온 뒤 아직 저장하지 않음(태스크 5)
    imported: bool = False
    # 단계 블록으로 만든 흐름의 단계 설정(JSON). 없으면 그래프만 있는 흐름(단계 블록 설계 2장)
    stages_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))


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
    # 되돌림 연결별 쓴 횟수(JSON: {"<연결 순번>": 1}). 없으면 아직 안 씀
    loops_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # 라벨 트리거로 시작했으면 {"kind": "label", "label": ..., "actor": ...}. 없으면 수동
    trigger_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))


class StepRow(SQLModel, table=True):
    __tablename__ = "steps"
    __table_args__ = (Index("ux_steps_run_node_iteration", "run_id", "node_id", "iteration", unique=True),)

    id: str = Field(primary_key=True, max_length=32)
    run_id: str = Field(index=True, max_length=32)
    node_id: str = Field(max_length=64)
    # 되돌림 회차(0부터). 노드마다 가장 큰 회차가 "현재 단계"
    iteration: int = 0
    # 되돌림으로 받은 입력(JSON: {"<입력 포트>": 값}). 반복 구간의 도착 단계만
    loop_inputs_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # 채우지 않은 갈래 때문에 건너뛰었는지(실행이 끝나 건너뛴 것과 구분)
    skipped_branch: bool = False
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


class SkillRow(SQLModel, table=True):
    __tablename__ = "skills"

    id: str = Field(primary_key=True, max_length=32)
    name: str = Field(max_length=64)
    description: str = Field(default="", max_length=500)
    # BUILTIN·UPLOAD·LOCAL_CLAUDE·GITHUB·MARKETPLACE
    source_kind: str = Field(index=True, max_length=20)
    source_json: str = Field(sa_column=Column(Text, nullable=False))
    # 같은 출처를 다시 들여오면 업데이트로 보내기 위한 열쇠(예: GITHUB:owner/repo:path). 없으면 None.
    # 고유(0004): 동시에 두 번 들여와도 한 줄만 남는다
    source_key: str | None = Field(default=None, index=True, unique=True, max_length=400)
    license: str | None = Field(default=None, max_length=100)
    stages_json: str = Field(sa_column=Column(Text, nullable=False))
    trusted_stages_json: str = Field(sa_column=Column(Text, nullable=False))
    content_hash: str = Field(max_length=64)
    enabled: bool = True
    version: int = 1
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SkillFileRow(SQLModel, table=True):
    __tablename__ = "skill_files"

    skill_id: str = Field(primary_key=True, max_length=32, foreign_key="skills.id", ondelete="CASCADE")
    path: str = Field(primary_key=True, max_length=200)
    content: str = Field(sa_column=Column(Text, nullable=False))
    size: int


class SkillSourceRow(SQLModel, table=True):
    __tablename__ = "skill_sources"

    id: str = Field(primary_key=True, max_length=32)
    repo: str = Field(max_length=140, unique=True)
    name: str = Field(default="", max_length=100)
    index_json: str = Field(sa_column=Column(Text, nullable=False))
    fetched_at: datetime | None = None
    fetched_commit: str | None = Field(default=None, max_length=40)
    created_at: datetime = Field(default_factory=utcnow)


class SettingRow(SQLModel, table=True):
    __tablename__ = "settings"

    key: str = Field(primary_key=True, max_length=64)
    value_json: str = Field(sa_column=Column(Text, nullable=False))
    version: int = 1
    updated_at: datetime = Field(default_factory=utcnow)


class RunSkillRow(SQLModel, table=True):
    """실행 때 고정한 스킬 사본. 스킬을 지워도 남도록 skills에 FK를 두지 않는다."""

    __tablename__ = "run_skills"

    run_id: str = Field(primary_key=True, max_length=32)
    node_id: str = Field(primary_key=True, max_length=64)
    position: int = Field(primary_key=True)
    skill_id: str = Field(max_length=32)
    name: str = Field(max_length=64)
    # 출처 종류(kind)와 레포·경로·커밋 등
    source_json: str = Field(sa_column=Column(Text, nullable=False))
    content_hash: str = Field(max_length=64)
    files_json: str = Field(sa_column=Column(Text, nullable=False))


class TriggerEventRow(SQLModel, table=True):
    """처리한 라벨 이벤트(같은 이벤트로 두 번 실행하지 않는다)."""

    __tablename__ = "trigger_events"
    __table_args__ = (Index("ux_trigger_events_event", "flow_id", "repo", "issue", "event_id", unique=True),)

    id: str = Field(primary_key=True, max_length=32)
    flow_id: str = Field(max_length=32)
    repo: str = Field(max_length=140)
    issue: int
    event_id: int = Field(sa_column=Column(BigInteger, nullable=False))
    actor: str = Field(max_length=100)
    # started · denied · failed · budget(하루·한 달 비용 한도에 닿아 실행을 만들지 않음, 설계 P5 4.3)
    outcome: str = Field(max_length=20)
    run_id: str | None = Field(default=None, max_length=32)
    created_at: datetime = Field(default_factory=utcnow)


class NotificationSentRow(SQLModel, table=True):
    """보낸 알림(같은 실행·같은 사건은 서버를 다시 켜도 한 번만)."""

    __tablename__ = "notifications_sent"
    __table_args__ = (Index("ux_notifications_sent_run_event", "run_id", "event_key", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    run_id: str = Field(max_length=32)
    event_key: str = Field(max_length=80)
    created_at: datetime = Field(default_factory=utcnow)


class RepoRow(SQLModel, table=True):
    """등록한 레포(설계 P4 4.1). 로컬 폴더는 읽기만 한다(그 폴더에서 실행하지 않는다)."""

    __tablename__ = "repos"
    __table_args__ = (Index("ux_repos_repo_lower", "repo_lower", unique=True),)

    id: str = Field(primary_key=True, max_length=32)
    repo: str = Field(max_length=200)
    # 같은 레포를 대소문자만 다르게 두 번 넣지 않도록
    repo_lower: str = Field(max_length=200)
    title: str = Field(max_length=200)
    local_path: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    created_at: datetime = Field(default_factory=utcnow)
    last_checked_at: datetime | None = None
    last_passed: bool | None = None
    last_check_json: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
