"""`github.pr_feedback`: 열린 PR의 리뷰를 기다려 승인이면 `pr`, 지적이면 `feedback`으로 내보낸다(설계 P2 5장, API 5.1).

- `pollMinutes`마다 PR(`pulls/{n}`)·리뷰(`pulls/{n}/reviews`)·리뷰 코멘트(`pulls/{n}/comments`)를 읽는다.
- 세는 글: 로그인 모양이고 사람 계정(`type: User`, `[bot]`으로 끝나지 않음)이며 레포 권한이 `write` 이상인
  사람(라벨 트리거와 같은 확인, `collaborators/<login>/permission`)이 **들어온 PR의 머리 커밋**에 남긴 것만.
  리뷰는 `commit_id`, 코멘트는 `original_commit_id`가 머리 커밋이어야 한다. 그 밖의 글은 세지도 않는다.
- 사람마다 마지막 리뷰만 본다. 하나라도 `CHANGES_REQUESTED`거나, `countComments`일 때 코멘트(리뷰 코멘트·
  본문 있는 `COMMENTED` 리뷰)가 있으면 `feedback`(출처 `github`). 아니고 `APPROVED`가 있으면 `pr`을 그대로 내보낸다.
  지적이 승인보다 먼저다.
- 지적 글은 신뢰하지 않는 데이터다: 항목당 2KB·합계 32KB·50개(`make_feedback`), 구현 모델에는 태그로 감싸 넘긴다.
- PR이 닫혔거나 머리 커밋이 바뀌면(누가 다른 커밋을 올림) 더 기다리지 않고 실패한다.
- `timeoutHours`가 지나면 `FEEDBACK_TIMEOUT`. 다시 해도 되는 노드라 서버를 다시 켜면 처음부터 다시 기다린다.
- 기다리는 동안 `Step.waitMessage`에 마지막 확인 시각·읽은 리뷰 수를 적는다.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.nodes.change import FEEDBACK_ITEMS, make_feedback
from autoco_agent.nodes.common import parse_input
from autoco_agent.nodes.github_wait_ci import MAX_ERRORS, rate_wait
from autoco_agent.nodes.pr_value import PrValue, as_dict
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github_api import (
    LOGIN,
    GitHubApi,
    GitHubApiError,
    can_write,
    repo_path,
    with_query,
)

PER_PAGE = 100
MAX_PAGES = 10
EMPTY_REVIEW_TEXT = "변경을 요청했습니다(본문 없음)"


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="PR 리뷰 반영")

    pollMinutes: int = Field(default=5, ge=1, le=60, title="확인 주기(분)")
    timeoutHours: int = Field(default=24, ge=1, le=168, title="기다리는 시간 상한(시간)")
    countComments: bool = Field(
        default=True,
        title="코멘트도 지적으로 보기",
        description="끄면 변경 요청 리뷰만 지적으로 본다",
    )


@dataclass
class Reading:
    """한 번 읽은 결과(쓰기 권한자·머리 커밋 것만 남긴 뒤)."""

    total: int = 0  # 읽은 리뷰·코멘트 수(거르기 전)
    latest: dict[str, dict[str, Any]] = field(default_factory=dict)  # 사람 → 마지막 리뷰
    comments: list[dict[str, Any]] = field(default_factory=list)  # 리뷰 코멘트
    bodies: list[dict[str, Any]] = field(default_factory=list)  # 본문 있는 COMMENTED 리뷰


def author_of(item: Any) -> str | None:
    """사람 계정 로그인, 아니면 None(봇·지운 계정·이상한 모양)."""
    user = as_dict(as_dict(item).get("user"))
    login = user.get("login")
    if not isinstance(login, str) or not LOGIN.match(login) or login.endswith("[bot]"):
        return None
    if user.get("type") != "User":
        return None
    return login


def decide(reading: Reading, count_comments: bool) -> tuple[str, list[dict[str, Any]]] | None:
    """`("feedback", 항목)`·`("approved", [])`·아직이면 None."""
    items: list[dict[str, Any]] = []
    for login, review in reading.latest.items():
        if review.get("state") == "CHANGES_REQUESTED":
            body = review.get("body")
            text = body.strip() if isinstance(body, str) and body.strip() else EMPTY_REVIEW_TEXT
            items.append({"severity": "blocker", "author": login, "text": text})
    if count_comments:
        for review in reading.bodies:
            items.append({"author": review["_author"], "text": str(review["body"]).strip()})
        for comment in reading.comments:
            item: dict[str, Any] = {"author": comment["_author"], "text": str(comment["body"]).strip()}
            path, line = comment.get("path"), comment.get("line") or comment.get("original_line")
            if isinstance(path, str) and path:
                item["path"] = path
            if isinstance(line, int) and not isinstance(line, bool) and line > 0:
                item["line"] = line
            items.append(item)
    if items:
        return "feedback", items[:FEEDBACK_ITEMS]
    if any(r.get("state") == "APPROVED" for r in reading.latest.values()):
        return "approved", []
    return None


class Watcher:
    """한 단계 동안 PR 하나를 읽는다. 권한 확인은 로그인마다 한 번(단계 안에서만 기억)."""

    def __init__(self, api: GitHubApi, pr: PrValue) -> None:
        self.api = api
        self.pr = pr
        self.allowed: dict[str, bool] = {}

    def _path(self, *parts: str) -> str:
        return repo_path(self.pr.repo, "pulls", str(self.pr.number), *parts)

    async def state(self) -> tuple[str, str]:
        """(state, 머리 커밋)."""
        data = as_dict(await self.api.get(self._path()))
        head = as_dict(data.get("head")).get("sha")
        return str(data.get("state") or ""), head if isinstance(head, str) else ""

    async def _pages(self, part: str) -> list[Any]:
        items: list[Any] = []
        for page in range(1, MAX_PAGES + 1):
            data = await self.api.get(with_query(self._path(part), per_page=PER_PAGE, page=page))
            batch = data if isinstance(data, list) else []
            items += batch
            if len(batch) < PER_PAGE:
                break
        return items

    async def _trusted(self, login: str) -> bool:
        if login not in self.allowed:
            try:
                permission = await self.api.get(repo_path(self.pr.repo, "collaborators", login, "permission"))
            except GitHubApiError as error:
                if error.kind != "not_found":
                    raise
                permission = None
            self.allowed[login] = can_write(permission)
        return self.allowed[login]

    async def read(self) -> Reading:
        reviews = await self._pages("reviews")
        comments = await self._pages("comments")
        reading = Reading(total=len(reviews) + len(comments))
        head = self.pr.headSha
        for review in reviews:
            login = author_of(review)
            if login is None or as_dict(review).get("commit_id") != head:
                continue
            if review.get("state") not in ("APPROVED", "CHANGES_REQUESTED", "COMMENTED"):
                continue  # PENDING(아직 안 냄)·DISMISSED
            if not await self._trusted(login):
                continue
            if review["state"] == "COMMENTED":
                body = review.get("body")
                if isinstance(body, str) and body.strip():
                    reading.bodies.append({**review, "_author": login})
                continue  # 코멘트만 단 리뷰는 승인·변경 요청을 바꾸지 않는다
            reading.latest[login] = review  # GitHub는 오래된 것부터 준다
        for comment in comments:
            login = author_of(comment)
            if login is None or as_dict(comment).get("original_commit_id") != head:
                continue
            body = comment.get("body")
            if not isinstance(body, str) or not body.strip() or not await self._trusted(login):
                continue
            reading.comments.append({**comment, "_author": login})
        return reading


def wait_text(checked: datetime, total: int) -> str:
    return f"PR 리뷰를 기다리는 중(마지막 확인 {checked:%H:%M}, 읽은 리뷰 {total}개)"


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    pr = parse_input(PrValue, inputs.get("pr"))
    if pr is None or not pr.is_code_pr() or pr.number <= 0:
        return Failed(
            StepErrorCode.INVALID_INPUT,
            "PR 입력에 레포·번호·머리 커밋이 없습니다(github.pr v3이 낸 PR이어야 합니다)",
        )
    watcher = Watcher(GitHubApi(ctx.settings, ctx), pr)
    interval = ctx.settings.ci_poll_override_seconds or params.pollMinutes * 60.0
    deadline = time.monotonic() + params.timeoutHours * 3600
    errors = 0
    ctx.log("worker", f"PR #{pr.number}({pr.headSha[:12]})의 리뷰를 기다립니다")
    while True:
        try:
            reading = await _poll(watcher)
            errors = 0
        except GitHubApiError as error:
            if error.kind == "unavailable":
                return Failed(StepErrorCode.GITHUB_NOT_CONFIGURED)
            errors += 1
            if error.kind != "rate_limited" and errors >= MAX_ERRORS:
                return Failed(StepErrorCode.GITHUB_FAILED, "PR 리뷰를 읽지 못했습니다")
            wait = rate_wait(error) if error.kind == "rate_limited" else interval
            ctx.log(
                "worker",
                "GitHub 한도에 걸려 쉽니다"
                if error.kind == "rate_limited"
                else "GitHub 읽기 실패, 다시 해 봅니다",
            )
        else:
            if isinstance(reading, Failed):
                return reading
            result = _result(ctx, pr, reading, params.countComments)
            if result is not None:
                return result
            ctx.set_wait_message(wait_text(datetime.now().astimezone(), reading.total))
            wait = interval
        if time.monotonic() + wait > deadline:
            return Failed(
                StepErrorCode.FEEDBACK_TIMEOUT, f"{params.timeoutHours}시간 동안 승인도 지적도 없었습니다"
            )
        await asyncio.sleep(wait)


async def _poll(watcher: Watcher) -> Reading | Failed:
    """PR이 열려 있고 머리 커밋이 그대로일 때만 리뷰를 읽는다."""
    pr = watcher.pr
    state, head = await watcher.state()
    if state != "open":
        return Failed(StepErrorCode.NODE_FAILED, f"PR #{pr.number}이 닫혀 리뷰를 더 기다리지 않습니다")
    if head != pr.headSha:
        return Failed(
            StepErrorCode.NODE_FAILED,
            f"PR 머리 커밋이 {head[:12] or '(없음)'}로 바뀌었습니다(누가 다른 커밋을 올렸습니다)",
        )
    return await watcher.read()


def _result(ctx: StepContext, pr: PrValue, reading: Reading, count_comments: bool) -> NodeResult | None:
    decision = decide(reading, count_comments)
    if decision is None:
        return None
    kind, items = decision
    if kind == "approved":
        names = ", ".join(sorted(k for k, r in reading.latest.items() if r.get("state") == "APPROVED"))
        ctx.log("worker", f"PR #{pr.number} 승인: {names}")
        return Succeeded({"pr": pr.model_dump(mode="json")})
    authors = sorted({i["author"] for i in items})
    ctx.log("worker", f"PR #{pr.number}에 지적 {len(items)}개: " + ", ".join(authors))
    summary = f"PR #{pr.number} 리뷰 지적 {len(items)}개({', '.join(authors)})"
    return Succeeded({"feedback": make_feedback("github", summary, items)})


DEFINITION = NodeDefinition(
    NodeSpec(
        type="github.pr_feedback",
        type_version=1,
        title="PR 리뷰 반영",
        description="열린 PR의 리뷰를 기다린다. 쓰기 권한자가 승인하면 다음으로, 지적하면 되돌림으로",
        category="github",
        inputs=(Port("pr", PortType.PR, "PR"),),
        outputs=(
            Port("pr", PortType.PR, "승인됨", branch=True),
            Port("feedback", PortType.FEEDBACK, "지적", branch=True),
        ),
        params_model=Params,
        permissions=frozenset(),
        timeout_seconds=168 * 3600 + 600,
        retry_safe=True,
    ),
    execute,
)
