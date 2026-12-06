"""포트 타입. 연결은 같은 타입끼리만 한다."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class PortType(StrEnum):
    REPO = "repo"  # 복제한 작업 폴더·커밋
    ISSUE = "issue"
    SPEC = "spec"  # 설계 글·태스크
    APPROVAL = "approval"
    PR = "pr"
    FLOW = "flow"  # 값 없이 순서만 잇는다


PORT_TYPE_TITLES: dict[PortType, str] = {
    PortType.REPO: "레포",
    PortType.ISSUE: "이슈",
    PortType.SPEC: "설계",
    PortType.APPROVAL: "승인",
    PortType.PR: "PR",
    PortType.FLOW: "순서",
}


@dataclass(frozen=True)
class Port:
    name: str
    type: PortType
    title: str
    required: bool = True
