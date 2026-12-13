from __future__ import annotations

from typing import Any

import pytest

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.registry import Failed, Succeeded
from autoco_agent.nodes import ai_design
from autoco_agent.nodes.change import ChangeValue
from autoco_agent.nodes.common import SpecValue
from autoco_agent.nodes.design_report import check_report, demote
from autoco_agent.nodes.github_pr import design_document, design_pr_body
from autoco_agent.nodes.github_pr_v3 import pr_body
from autoco_agent.runtime.claude import ModelRun

GOOD = """## 한눈에 보기

즐겨찾기한 지역에 새 글이 올라오면 알림을 보냅니다.

## 핵심 내용

- 지역을 즐겨찾기로 저장합니다
- 새 글이 오면 하루 한 번 알립니다
- 알림은 끌 수 있습니다

## 기능별 설계

### 즐겨찾기

- 지역 옆 별 단추로 저장합니다
- 최대 다섯 곳까지 저장합니다

## 영향 범위와 확인 사항

- 저장 데이터에 즐겨찾기 목록이 생깁니다
- 알림 시각을 정해 주세요
"""

GOOD_EN = """## At a glance

Send a notice when a saved area gets a new post.

## Key points

- Save areas
- Notify once a day
- Notices can be turned off

## Design by feature

### Saved areas

- A star button saves an area

## Impact and questions

- Saved data gains a list of areas
"""


def test_good_reports_pass_in_either_language() -> None:
    assert check_report(GOOD) == (GOOD.strip(), None)
    assert check_report(GOOD_EN) == (GOOD_EN.strip(), None)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda r: "", "비었습니다"),
        (lambda r: r + "가" * 4000, "4000자"),
        (lambda r: r.replace("별 단추", "`Star` 단추"), "코드 표시"),
        (lambda r: r.replace("별 단추", "lib/kv/favorites.ts 단추"), "파일 이름"),
        (lambda r: r.replace("별 단추", "app/api/favorites 단추"), "파일 경로"),
        (lambda r: r.replace("별 단추", "[별](https://x.test) 단추"), "링크"),
        (lambda r: r.replace("별 단추", "<b>별</b> 단추"), "HTML"),
        (lambda r: r + "\n| a | b |\n|---|---|\n", "표"),
        (lambda r: "머리말\n\n" + r, "시작해야"),
        (lambda r: r.replace("## 핵심 내용", "## 주요 내용"), "절 이름"),
        (lambda r: r.replace("### 즐겨찾기", "즐겨찾기"), "소제목"),
        (lambda r: r.replace("## 핵심 내용\n", "## 핵심 내용\n\n### 하나\n"), "제목"),
        (lambda r: r.replace("- 알림은 끌 수 있습니다\n", ""), "목록 3~6개"),
        (lambda r: r.replace("즐겨찾기한 지역에", "가" * 401), "한눈에 보기"),
    ],
)
def test_bad_reports_are_dropped_with_a_reason(change: Any, reason: str) -> None:
    report, why = check_report(change(GOOD))
    assert report is None
    assert why is not None and reason in why


def test_demote_lowers_headings_only() -> None:
    assert demote("## 가\n- # 아님\n### 나") == "### 가\n- # 아님\n#### 나"


def _spec(report: str | None) -> SpecValue:
    return SpecValue.model_validate(
        {
            "title": "T",
            "markdown": "## 목표\n\nbody",
            "report": report,
            "tasks": [{"key": "T1", "title": "a", "description": "d", "acceptanceCriteria": ["c"]}],
        }
    )


def test_design_doc_and_pr_body_put_the_report_first() -> None:
    doc = design_document(5, "", _spec(GOOD.strip()))
    assert doc.index("## 요약") < doc.index("### 한눈에 보기") < doc.index("## 목표") < doc.index("## 태스크")
    body = design_pr_body(5, _spec(GOOD.strip()))
    assert "## 요약\n\n### 한눈에 보기" in body and body.endswith("Refs #5\n")
    plain = design_pr_body(5, _spec(None))
    assert "요약" not in plain and "Refs #5" in plain
    assert "요약" not in design_document(5, "", _spec(None))


def test_code_pr_body_folds_the_report() -> None:
    change = ChangeValue.model_validate(
        {"repo": "o/r", "branch": "b", "baseSha": "a" * 40, "headSha": "b" * 40}
    )
    body = pr_body(change, _spec(GOOD.strip()), 3, None)
    assert "<details><summary>설계 요약</summary>" in body and "### 한눈에 보기" in body
    assert "설계 요약" not in pr_body(change, _spec(None), 3, None)


class _Ctx:
    def __init__(self) -> None:
        self.logs: list[tuple[str, str, bool]] = []

    def log(self, kind: str, text: str, tool: str | None = None, is_error: bool = False) -> None:
        self.logs.append((kind, text, is_error))


def _run(output: dict[str, Any]) -> ModelRun:
    return ModelRun(output=output, usage=None, error=None, detail="")


def test_design_result_keeps_a_good_report_and_drops_a_bad_one() -> None:
    base = {"title": "T", "markdown": "m", "tasks": []}
    ctx = _Ctx()
    ok = ai_design._to_result(ctx, _run({**base, "report": GOOD}), "claude")  # type: ignore[arg-type]
    assert isinstance(ok, Succeeded) and ok.outputs["spec"]["report"] == GOOD.strip()
    assert ctx.logs == []
    bad = ai_design._to_result(ctx, _run({**base, "report": "`x`"}), "claude")  # type: ignore[arg-type]
    assert isinstance(bad, Succeeded) and bad.outputs["spec"]["report"] is None
    assert ctx.logs and "사람용 요약을 쓰지 않습니다" in ctx.logs[0][1] and ctx.logs[0][2]
    missing = ai_design._to_result(_Ctx(), _run(base), "claude")  # type: ignore[arg-type]
    assert isinstance(missing, Succeeded) and missing.outputs["spec"]["report"] is None


def test_old_spec_values_without_report_still_parse() -> None:
    spec = SpecValue.model_validate({"title": "T", "markdown": "m", "tasks": []})
    assert spec.report is None
    failed = ai_design._to_result(_Ctx(), ModelRun(output=None, usage=None, error=None, detail="x"), "claude")  # type: ignore[arg-type]
    assert isinstance(failed, Failed) and failed.code == StepErrorCode.MODEL_FAILED
