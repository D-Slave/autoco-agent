"""`github.wait_ci`: PR 머리 커밋의 GitHub 검사(check runs·commit status)가 모두 끝날 때까지 기다린다(설계 P1 5장·7.2).

- `pollSeconds`마다 읽고 `timeoutMinutes`가 지나면 `CI_TIMEOUT`. 다시 해도 되는 노드라 서버를 다시 켜면 처음부터 다시 기다린다.
- 하나라도 실패(failure·timed_out·cancelled·action_required·startup_failure·stale, status failure·error)면 `failed`에
  지적(출처 `ci`, 검사 이름·제목·요약만, 로그 본문은 넣지 않음). 모두 통과면 `passed`에 `pr.ci`를 붙여서.
- 검사가 하나도 없으면 `NO_CHECKS_POLLS`번 읽을 때까지 기다린 뒤 "검사 없음"으로 통과시킨다(CI가 없는 레포).
- `ignore`의 이름은 보지 않는다. 한도에 걸리면 GitHub가 알려 준 시각까지(시간 제한 안에서) 쉰다.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.nodes.change import make_feedback
from autoco_agent.nodes.common import parse_input
from autoco_agent.nodes.pr_value import CiCheck, CiValue, PrValue, as_dict
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github_api import GitHubApi, GitHubApiError, repo_path, with_query

FAILED_CONCLUSIONS = frozenset(
    {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"}
)
NO_CHECKS_POLLS = 3
MAX_ERRORS = 3
SUMMARY_LIMIT = 500


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="CI 기다리기")

    pollSeconds: int = Field(default=60, ge=30, le=600, title="확인 주기(초)")
    timeoutMinutes: int = Field(default=60, ge=5, le=360, title="시간 제한(분)")
    ignore: list[Annotated[str, StringConstraints(min_length=1, max_length=200)]] = Field(
        default=[],
        title="무시할 검사",
        description="이 이름의 검사는 보지 않는다",
        max_length=50,
        json_schema_extra={"x-widget": "string-list"},
    )


class Snapshot(BaseModel):
    pending: list[str] = Field(default_factory=list)
    passed: list[CiCheck] = Field(default_factory=list)
    failed: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.pending or self.passed or self.failed)


def summarize(runs: Any, statuses: Any, ignore: frozenset[str]) -> Snapshot:
    """check-runs 응답과 combined status 응답 → 대기·통과·실패. 같은 이름은 마지막(최신) 것만."""
    snap = Snapshot()
    latest: dict[str, dict[str, Any]] = {}
    for run in (runs or {}).get("check_runs", []) if isinstance(runs, dict) else []:
        if isinstance(run, dict) and isinstance(run.get("name"), str) and run["name"] not in ignore:
            latest.setdefault(run["name"], run)  # GitHub는 최신 것을 먼저 준다
    for name, run in latest.items():
        status, conclusion = run.get("status"), run.get("conclusion")
        output = as_dict(run.get("output"))
        if status != "completed":
            snap.pending.append(name)
        elif conclusion in FAILED_CONCLUSIONS:
            snap.failed.append(_failure(name, str(conclusion), output.get("title"), output.get("summary")))
        else:
            snap.passed.append(CiCheck(name=name, conclusion=str(conclusion or "success")))
    for item in (statuses or {}).get("statuses", []) if isinstance(statuses, dict) else []:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("context"), str)
            or item["context"] in ignore
        ):
            continue
        name, state = item["context"], item.get("state")
        if state == "pending":
            snap.pending.append(name)
        elif state in ("failure", "error"):
            snap.failed.append(_failure(name, str(state), item.get("description"), None))
        else:
            snap.passed.append(CiCheck(name=name, conclusion=str(state)))
    return snap


def _failure(name: str, conclusion: str, title: Any, summary: Any) -> dict[str, Any]:
    parts = [f"{name}: {conclusion}"]
    parts += [str(x)[:SUMMARY_LIMIT] for x in (title, summary) if isinstance(x, str) and x.strip()]
    return {"name": name, "conclusion": conclusion, "text": "\n".join(parts)}


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    pr = parse_input(PrValue, inputs.get("pr"))
    if pr is None or not pr.is_code_pr():
        return Failed(
            StepErrorCode.INVALID_INPUT,
            "PR 입력에 레포·머리 커밋이 없습니다(github.pr v3이 낸 PR이어야 합니다)",
        )
    api = GitHubApi(ctx.settings, ctx)
    interval = ctx.settings.ci_poll_override_seconds or float(params.pollSeconds)
    deadline = time.monotonic() + params.timeoutMinutes * 60
    ignore = frozenset(params.ignore)
    polls = errors = 0
    ctx.log("worker", f"{pr.headSha[:12]}의 GitHub 검사를 기다립니다")
    while True:
        try:
            snap = await _read(api, pr, ignore)
            errors = 0
        except GitHubApiError as error:
            if error.kind == "unavailable":
                return Failed(StepErrorCode.GITHUB_NOT_CONFIGURED)
            errors += 1
            if error.kind != "rate_limited" and errors >= MAX_ERRORS:
                return Failed(StepErrorCode.GITHUB_FAILED, "GitHub 검사를 읽지 못했습니다")
            wait = _rate_wait(error) if error.kind == "rate_limited" else interval
            ctx.log(
                "worker",
                "GitHub 한도에 걸려 쉽니다"
                if error.kind == "rate_limited"
                else "GitHub 읽기 실패, 다시 해 봅니다",
            )
        else:
            polls += 1
            result = _decide(ctx, pr, snap, polls)
            if result is not None:
                return result
            wait = interval
        if time.monotonic() + wait > deadline:
            return Failed(StepErrorCode.CI_TIMEOUT, f"{params.timeoutMinutes}분 안에 끝나지 않았습니다")
        await asyncio.sleep(wait)


async def _read(api: GitHubApi, pr: PrValue, ignore: frozenset[str]) -> Snapshot:
    commit = repo_path(pr.repo, "commits", pr.headSha)
    runs = await api.get(with_query(f"{commit}/check-runs", per_page=100, filter="latest"))
    statuses = await api.get(with_query(f"{commit}/status", per_page=100))
    return summarize(runs, statuses, ignore)


def _rate_wait(error: GitHubApiError) -> float:
    if error.retry_at is None:
        return 60.0
    return max(5.0, min(900.0, (error.retry_at - datetime.now(UTC)).total_seconds()))


def _decide(ctx: StepContext, pr: PrValue, snap: Snapshot, polls: int) -> NodeResult | None:
    if snap.failed:
        names = ", ".join(f["name"] for f in snap.failed)
        ctx.log("worker", f"GitHub 검사 실패: {names}", is_error=True)
        items = [{"severity": "blocker", "text": f["text"]} for f in snap.failed]
        summary = f"GitHub 검사 {len(snap.failed)}개 실패: {names}"
        return Succeeded({"failed": make_feedback("ci", summary, items)})
    if snap.pending:
        ctx.log("worker", f"기다리는 검사 {len(snap.pending)}개: " + ", ".join(snap.pending[:10]))
        return None
    if snap.empty and polls < NO_CHECKS_POLLS:
        ctx.log("worker", "아직 검사가 없습니다")
        return None
    if snap.empty:
        ctx.log("worker", "이 커밋에는 GitHub 검사가 없어 통과로 봅니다")
    else:
        ctx.log("worker", f"GitHub 검사 {len(snap.passed)}개 모두 통과")
    ci = CiValue(checkedSha=pr.headSha, passed=True, checks=snap.passed)
    return Succeeded({"passed": pr.model_copy(update={"ci": ci}).model_dump(mode="json")})


DEFINITION = NodeDefinition(
    NodeSpec(
        type="github.wait_ci",
        type_version=1,
        title="CI 기다리기",
        description="PR 머리 커밋의 GitHub 검사가 끝날 때까지 기다린다. 실패하면 되돌림으로",
        category="github",
        inputs=(Port("pr", PortType.PR, "PR"),),
        outputs=(
            Port("passed", PortType.PR, "통과", branch=True),
            Port("failed", PortType.FEEDBACK, "실패", branch=True),
        ),
        params_model=Params,
        permissions=frozenset(),
        timeout_seconds=360 * 60 + 600,
        retry_safe=True,
    ),
    execute,
)
