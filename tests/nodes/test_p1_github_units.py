"""P1 GitHub 노드의 순수 함수: 검사 요약, 병합 조건, 설계 문서 커밋 확인, 코드 PR 입력 규칙·본문."""

from __future__ import annotations

from typing import Any

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.registry import Failed
from autoco_agent.nodes.change import ChangeValue, ChecksValue
from autoco_agent.nodes.common import ApprovalValue
from autoco_agent.nodes.github_merge import doc_commit_ok, live_conditions, static_conditions
from autoco_agent.nodes.github_pr_v3 import _check_inputs, pr_body, pr_title
from autoco_agent.nodes.github_wait_ci import summarize
from autoco_agent.nodes.pr_value import CiValue, PrValue

A, B, C = "a" * 40, "b" * 40, "c" * 40
YES, NO = ApprovalValue(approved=True), ApprovalValue(approved=False)


def change(**kw: Any) -> ChangeValue:
    base: dict[str, Any] = {
        "repo": "o/r",
        "branch": "autoco-agent/run-1",
        "baseBranch": "main",
        "baseSha": A,
        "headSha": B,
    }
    return ChangeValue.model_validate({**base, **kw})


def pr(**kw: Any) -> PrValue:
    base: dict[str, Any] = {
        "url": "https://github.com/o/r/pull/7",
        "number": 7,
        "branch": "b",
        "repo": "o/r",
        "headSha": B,
        "baseBranch": "main",
        "localChecks": ChecksValue(checkedSha=B, passed=True),
        "ci": CiValue(checkedSha=B, passed=True),
    }
    return PrValue.model_validate({**base, **kw})


def test_summarize_check_runs_and_statuses() -> None:
    runs = {
        "check_runs": [
            {"name": "build", "status": "completed", "conclusion": "success"},
            {"name": "lint", "status": "in_progress", "conclusion": None},
            {"name": "e2e", "status": "completed", "conclusion": "timed_out", "output": {"title": "느림"}},
            {"name": "build", "status": "completed", "conclusion": "failure"},  # 옛 것(뒤에 온 같은 이름)
            {"name": "flaky", "status": "completed", "conclusion": "failure"},
            {"name": "docs", "status": "completed", "conclusion": "skipped"},
        ]
    }
    statuses = {
        "statuses": [
            {"context": "ci/legacy", "state": "error", "description": "죽음"},
            {"context": "x", "state": "pending"},
        ]
    }
    snap = summarize(runs, statuses, frozenset({"flaky"}))
    assert [c.name for c in snap.passed] == ["build", "docs"]
    assert snap.pending == ["lint", "x"]
    assert [f["name"] for f in snap.failed] == ["e2e", "ci/legacy"]
    assert snap.failed[0]["text"] == "e2e: timed_out\n느림"
    assert summarize(None, "garbage", frozenset()).empty


def test_static_merge_conditions() -> None:
    assert static_conditions(pr(), YES) == []
    assert static_conditions(pr(), NO) == ["사람 승인"]
    assert static_conditions(pr(localChecks=None, ci=None), YES) == ["로컬 검사 통과", "GitHub 검사 통과"]
    stale = pr(localChecks=ChecksValue(checkedSha=A, passed=True), ci=CiValue(checkedSha=A, passed=True))
    assert static_conditions(stale, YES) == [
        "로컬 검사가 PR 머리 커밋에서 돈 것",
        "GitHub 검사가 PR 머리 커밋에서 돈 것",
    ]
    # 우리 노드가 검사 뒤 올린 설계 문서 커밋이면 GitHub에서 다시 확인하도록 넘긴다
    assert (
        static_conditions(pr(localChecks=ChecksValue(checkedSha=A, passed=True), docCommit=True), YES) == []
    )


def test_doc_commit_must_be_one_doc_file_on_the_checked_commit() -> None:
    good = {"parents": [{"sha": A}], "files": [{"filename": "docs/x.md"}]}
    assert doc_commit_ok(good, A, "docs/x.md")
    assert not doc_commit_ok(
        {**good, "files": [{"filename": "docs/x.md"}, {"filename": "src/a.py"}]}, A, "docs/x.md"
    )
    assert not doc_commit_ok({**good, "parents": [{"sha": C}]}, A, "docs/x.md")
    assert not doc_commit_ok({**good, "parents": [{"sha": A}, {"sha": C}]}, A, "docs/x.md")
    assert not doc_commit_ok(None, A, "docs/x.md")


def test_live_merge_conditions() -> None:
    open_pull = {"state": "open", "merged": False, "head": {"sha": B}, "base": {"ref": "main"}}
    assert live_conditions(open_pull, pr()) == []
    assert live_conditions({**open_pull, "state": "closed"}, pr()) == ["PR이 열려 있음"]
    assert live_conditions({**open_pull, "head": {"sha": C}}, pr()) == ["PR 머리 커밋이 검사한 커밋 그대로임"]
    assert live_conditions({**open_pull, "base": {"ref": "dev"}}, pr()) == ["기본 브랜치가 그대로임"]
    assert live_conditions([], pr()) == ["GitHub PR 정보"]


def test_code_pr_input_rules() -> None:
    ok = change().model_dump(mode="json")
    assert not isinstance(_check_inputs({"change": ok}), Failed)
    sensitive = change(sensitive=True, sensitivePaths=[".github/x.yml"]).model_dump(mode="json")
    assert _check_inputs({"change": sensitive}) == Failed(
        StepErrorCode.SENSITIVE_CHANGE, "민감 경로를 바꾼 변경은 사람 승인을 연결해야 PR을 엽니다"
    )
    assert not isinstance(_check_inputs({"change": sensitive, "approval": YES.model_dump()}), Failed)
    rejected = _check_inputs({"change": ok, "approval": NO.model_dump()})
    assert isinstance(rejected, Failed) and rejected.code == StepErrorCode.INVALID_INPUT
    no_base = _check_inputs({"change": change(baseBranch="").model_dump(mode="json")})
    assert isinstance(no_base, Failed) and no_base.code == StepErrorCode.INVALID_INPUT


def test_pr_body_and_title() -> None:
    files = [{"path": f"f{i}.py", "added": 1, "removed": 0} for i in range(52)]
    value = change(
        files=files,
        truncatedFiles=3,
        summary="첫 줄 요약\n둘째 줄",
        sensitive=True,
        sensitivePaths=["CLAUDE.md"],
    )
    body = pr_body(value, None, 12, "docs/x.md")
    assert "- … 그 밖 5개" in body and "`docs/x.md` (설계 문서)" in body
    assert "- 돌리지 않음" in body and "`CLAUDE.md`" in body and body.rstrip().endswith("Refs #12")
    assert "Refs" not in pr_body(value, None, None, None)
    assert pr_title(value, None) == "첫 줄 요약"
    assert pr_title(change(), None) == "autoco-agent 변경"
