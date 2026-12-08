"""알림 글(P2 API 2.2). 남이 쓴 글(이슈 제목·본문)과 모델이 쓴 글·검사 출력·파일 이름은 넣지 않는다.

넣는 것: 흐름 이름(사용자가 정함, 100자), 레포·이슈 번호, 사건, PR 번호, 이 컴퓨터의 실행 상세 주소(열쇠 없음).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

EventKind = Literal["waitingHuman", "succeeded", "failed", "rejected", "cancelled", "labelTriggered"]

EVENT_TITLES: dict[EventKind, str] = {
    "waitingHuman": "승인 대기",
    "succeeded": "성공",
    "failed": "실패",
    "rejected": "반려됨",
    "cancelled": "취소됨",
    "labelTriggered": "라벨로 시작",
}
# 설정의 사건 키(반려·취소는 하나로 켜고 끈다)
SETTING_OF: dict[EventKind, str] = {
    "waitingHuman": "waitingHuman",
    "succeeded": "succeeded",
    "failed": "failed",
    "rejected": "rejectedOrCancelled",
    "cancelled": "rejectedOrCancelled",
    "labelTriggered": "labelTriggered",
}
FLOW_NAME_LIMIT = 100
GROUP_NAMES = 5
TEST_TITLE = "autoco-agent 알림 시험"
TEST_BODY = "알림이 이렇게 보입니다."
_REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class Notice:
    kind: EventKind
    run_id: str
    flow_name: str
    repo: str | None = None
    issue: int | None = None
    pr: int | None = None
    # 실패면 오류 코드의 고정 제목(사용자·모델 글이 아니다)
    error_title: str | None = None


@dataclass(frozen=True)
class Message:
    title: str
    lines: tuple[str, ...]
    # Slack 글(서식 이스케이프·링크 포함)
    slack: str

    @property
    def body(self) -> str:
        return "\n".join(self.lines)


def clean_flow_name(name: str) -> str:
    text = _CONTROL.sub(" ", name).strip() or "이름 없는 흐름"
    return text if len(text) <= FLOW_NAME_LIMIT else text[: FLOW_NAME_LIMIT - 1] + "…"


def slack_escape(text: str) -> str:
    """Slack mrkdwn의 제어 문자(`&`·`<`·`>`)만 바꾼다. 멘션·링크는 `<…>`로만 만들어지므로 이걸로 막힌다."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def safe_repo(value: object) -> str | None:
    return value if isinstance(value, str) and _REPO.match(value) else None


def safe_number(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 10**9 else None


def run_url(port: int, run_id: str) -> str:
    return f"http://127.0.0.1:{port}/runs/detail/?id={run_id}"


def _event_title(notice: Notice) -> str:
    base = EVENT_TITLES[notice.kind]
    if notice.kind == "failed" and notice.error_title:
        return f"{base}: {notice.error_title}"
    return base


def _where(notice: Notice) -> str:
    parts = []
    if notice.repo:
        parts.append(f"{notice.repo}#{notice.issue}" if notice.issue else notice.repo)
    if notice.pr:
        parts.append(f"PR #{notice.pr}")
    return " · ".join(parts)


def single(notice: Notice, port: int) -> Message:
    title = f"autoco-agent · {_event_title(notice)}"
    name = clean_flow_name(notice.flow_name)
    where = _where(notice)
    head = f"{name} · {where}" if where else name
    url = run_url(port, notice.run_id)
    slack_head = f"{slack_escape(name)} · {where}" if where else slack_escape(name)
    return Message(title, (head, url), f"*{title}*\n{slack_head}\n<{url}|실행 보기>")


def grouped(notices: list[Notice], port: int) -> Message:
    """1분 안에 몰린 같은 사건: `<사건> N건`과 흐름 이름(5개까지)."""
    if len(notices) == 1:
        return single(notices[0], port)
    title = f"autoco-agent · {EVENT_TITLES[notices[0].kind]} {len(notices)}건"
    names: list[str] = []
    for notice in notices:
        name = clean_flow_name(notice.flow_name)
        if name not in names:
            names.append(name)
    shown, rest = names[:GROUP_NAMES], len(names) - GROUP_NAMES
    tail = f" 외 {rest}개" if rest > 0 else ""
    text = ", ".join(shown) + tail
    runs = f"http://127.0.0.1:{port}/runs/"
    slack = f"*{title}*\n{', '.join(slack_escape(n) for n in shown)}{tail}\n<{runs}|실행 목록 보기>"
    return Message(title, (text, runs), slack)


def test_message() -> Message:
    return Message(TEST_TITLE, (TEST_BODY,), f"*{TEST_TITLE}*\n{TEST_BODY}")
