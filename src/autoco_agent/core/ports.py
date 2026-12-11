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
    CHANGE = "change"  # 작업 폴더 브랜치의 커밋(구현이 낸 변경)
    FEEDBACK = "feedback"  # 되돌림: 리뷰 지적·검사 실패·반려 메모
    RUNNER = "runner"  # 실행기와 모델(실행기 노드가 낸다, 설계 P3 3장)


PORT_TYPE_TITLES: dict[PortType, str] = {
    PortType.REPO: "레포",
    PortType.ISSUE: "이슈",
    PortType.SPEC: "설계",
    PortType.APPROVAL: "승인",
    PortType.PR: "PR",
    PortType.FLOW: "순서",
    PortType.CHANGE: "변경",
    PortType.FEEDBACK: "되돌림",
    PortType.RUNNER: "실행기",
}


@dataclass(frozen=True)
class Port:
    name: str
    type: PortType
    title: str
    required: bool = True
    # 출력만: 실행 때 채우지 않을 수 있는 갈래 포트(같은 노드의 갈래 포트 중 하나를 채운다)
    branch: bool = False
    # 입력만: 되돌림 연결의 도착이 될 수 있는 입력(늘 feedback 타입, 선택 입력)
    loop_target: bool = False
