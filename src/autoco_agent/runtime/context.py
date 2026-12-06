"""노드에 넘기는 단계 문맥. 노드는 이것으로만 로그를 남기고 작업 폴더·실행 입력을 본다."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from autoco_agent.config import Settings
from autoco_agent.core.permissions import Permission
from autoco_agent.core.skills import FrozenSkill
from autoco_agent.runtime.process import ProcessGroup
from autoco_agent.runtime.scrub import Scrubber

LogSink = Callable[[str, str, dict[str, Any]], None]


@dataclass
class StepContext:
    settings: Settings
    run_id: str
    step_id: str
    node_id: str
    work_dir: Path
    run_inputs: dict[str, Any]
    permissions: frozenset[Permission]
    _sink: LogSink
    processes: ProcessGroup = field(default_factory=ProcessGroup)
    # 실행 때 고정한 이 노드의 추가 스킬(run_skills 사본, 순서대로)
    skills: tuple[FrozenSkill, ...] = ()
    scrubber: Scrubber = field(init=False)

    def __post_init__(self) -> None:
        self.scrubber = Scrubber(work_dir=self.work_dir)

    def log(self, kind: str, text: str, tool: str | None = None, is_error: bool = False) -> None:
        """가린 뒤 2KB에서 잘라 남긴다."""
        self._sink(kind, self.scrubber.head(text), {"tool": tool, "isError": is_error})

    def require(self, permission: Permission) -> None:
        if permission not in self.permissions:
            raise PermissionError(f"node did not declare {permission}")
