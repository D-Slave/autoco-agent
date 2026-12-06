"""레포 검사 설정 `.autoco-agent.yml` 읽기(설계 P1 6장).

- YAML은 `safe_load`, 파일 64KB, `setup`·`checks` 합쳐 20개까지.
- `run`은 인자 배열(셸 없음). 문자열 한 줄이면 샌드박스 안 `/bin/sh -c`로 돈다.
- `network`(호스트 이름 목록)는 `setup`에만. `timeoutMinutes`는 기본 10, 최대 60.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from autoco_agent.runtime.egress import valid_host_pattern

FILE_NAME = ".autoco-agent.yml"
MAX_BYTES = 64 * 1024
MAX_STEPS = 20
DEFAULT_TIMEOUT_MINUTES = 10


class ChecksConfigError(ValueError):
    """설정 파일이 틀렸다(메시지는 사용자에게 보여도 되는 글)."""


class CheckStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    run: list[str] | str
    timeoutMinutes: int = Field(default=DEFAULT_TIMEOUT_MINUTES, ge=1, le=60)
    network: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("run")
    @classmethod
    def _run(cls, value: list[str] | str) -> list[str] | str:
        if isinstance(value, str):
            if not value.strip() or "\n" in value.strip() or len(value) > 4000:
                raise ValueError("run 문자열은 비어 있지 않은 한 줄(4000자 이하)이어야 합니다")
            return value.strip()
        if not value or len(value) > 200 or any(not part or "\0" in part for part in value):
            raise ValueError("run 배열은 빈 값 없이 1~200개여야 합니다")
        return value

    @field_validator("network")
    @classmethod
    def _network(cls, value: list[str]) -> list[str]:
        bad = [host for host in value if not valid_host_pattern(host)]
        if bad:
            raise ValueError("network에는 소문자 호스트 이름만 쓸 수 있습니다(*.example.com 한 단계까지)")
        return value


class ChecksConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    setup: list[CheckStep] = Field(default_factory=list)
    checks: list[CheckStep] = Field(min_length=1)

    @model_validator(mode="after")
    def _limits(self) -> ChecksConfig:
        if len(self.setup) + len(self.checks) > MAX_STEPS:
            raise ValueError(f"setup·checks는 합쳐 {MAX_STEPS}개까지입니다")
        if any(step.network for step in self.checks):
            raise ValueError("network는 setup 단계에만 쓸 수 있습니다")
        return self


@dataclass(frozen=True)
class PlannedStep:
    name: str
    phase: Literal["setup", "check"]
    argv: list[str]
    timeout_seconds: int
    hosts: tuple[str, ...]


def shell_argv(run: list[str] | str) -> list[str]:
    """stderr를 stdout에 합쳐 한 줄씩 읽게 한다. 배열은 셸이 해석하지 않는다(`"$@"`)."""
    if isinstance(run, str):
        return ["/bin/sh", "-c", "exec 2>&1\n" + run]
    return ["/bin/sh", "-c", 'exec "$@" 2>&1', "sh", *run]


def parse_config(data: bytes) -> ChecksConfig:
    if len(data) > MAX_BYTES:
        raise ChecksConfigError(f"{FILE_NAME}가 {MAX_BYTES // 1024}KB보다 큽니다")
    try:
        raw: Any = yaml.safe_load(data.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError):
        raise ChecksConfigError(f"{FILE_NAME}를 YAML로 읽을 수 없습니다") from None
    if not isinstance(raw, dict):
        raise ChecksConfigError(f"{FILE_NAME}의 맨 위는 매핑이어야 합니다")
    try:
        return ChecksConfig.model_validate(raw)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "(맨 위)"
        raise ChecksConfigError(f"{where}: {first['msg']}") from None


def plan(config: ChecksConfig) -> list[PlannedStep]:
    steps = [("setup", step) for step in config.setup] + [("check", step) for step in config.checks]
    return [
        PlannedStep(
            name=step.name,
            phase="setup" if phase == "setup" else "check",
            argv=shell_argv(step.run),
            timeout_seconds=step.timeoutMinutes * 60,
            hosts=tuple(step.network),
        )
        for phase, step in steps
    ]
