"""`pr` 포트 값(P0 `{url, number, branch}`에 P1이 더한 칸). P0 값도 그대로 읽힌다(더한 칸은 기본값).

- `github.pr` v3이 `repo`·`headSha`·`baseBranch`·`sensitive`·`localChecks`·`docCommit`을 채운다.
- `github.wait_ci`가 `ci`를, `github.merge`가 `merged`·`mergeCommit`을 채운다.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.nodes.change import ChecksValue

SHA_PATTERN = r"^[0-9a-f]{40}$"


def as_dict(value: Any) -> dict[str, Any]:
    """GitHub 응답 조각이 객체면 그대로, 아니면 빈 dict."""
    return value if isinstance(value, dict) else {}


class CiCheck(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    conclusion: str


class CiValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    checkedSha: str = Field(pattern=SHA_PATTERN)
    passed: bool
    checks: list[CiCheck] = Field(default_factory=list)


class PrValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    url: str
    number: int = Field(ge=0)
    branch: str
    repo: str = ""
    headSha: str = ""
    baseBranch: str = ""
    sensitive: bool = False
    # 로컬 검사 결과(`check.run`이 붙인 것). checkedSha가 headSha와 같아야 병합 조건 ①
    localChecks: ChecksValue | None = None
    # 머리 커밋이 우리 노드가 검사 뒤에 올린 설계 문서 커밋인지(병합 노드가 GitHub에서 다시 확인한다)
    docCommit: bool = False
    docPath: str = ""
    ci: CiValue | None = None
    merged: bool = False
    mergeCommit: str | None = None

    def is_code_pr(self) -> bool:
        """P1 노드가 낸 PR인지(레포·머리 커밋이 있다)."""
        return bool(self.repo) and len(self.headSha) == 40
