"""설계의 사람용 요약(`report`) 규칙. 승인자가 먼저 읽는 짧은 글이라 모양을 서버가 검사한다.

규칙을 어기면 요약을 버리고(None) 상세 설계만 보인다. 실행은 실패하지 않는다.
"""

from __future__ import annotations

import re

MAX_REPORT = 4000
SCHEMA_MAX_REPORT = 8000
MAX_GLANCE = 400
KEY_POINTS = (3, 6)

HEADINGS: dict[str, tuple[str, str, str, str]] = {
    "ko": ("한눈에 보기", "핵심 내용", "기능별 설계", "영향 범위와 확인 사항"),
    "en": ("At a glance", "Key points", "Design by feature", "Impact and questions"),
}

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_ITEM = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+\S")
_FORBIDDEN: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"`"), "코드 표시(`)"),
    (re.compile(r"^\s*\|", re.MULTILINE), "표"),
    (re.compile(r"\]\(|https?://|www\.", re.IGNORECASE), "링크"),
    (re.compile(r"<\s*/?\s*[A-Za-z!]"), "HTML 태그"),
    (
        re.compile(
            r"(?<![A-Za-z0-9])[A-Za-z0-9_-]+\."
            r"(?:py|tsx?|jsx?|mjs|json|ya?ml|md|css|html?|sql|toml|sh|go|rs|java|kt|rb|php)(?![A-Za-z0-9])"
        ),
        "파일 이름",
    ),
    (re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+){2,}"), "파일 경로"),
)


def check_report(text: str) -> tuple[str | None, str | None]:
    """(통과한 요약, 버린 이유). 통과하면 이유는 None, 버리면 요약이 None."""
    report = text.strip()
    if not report:
        return None, "요약이 비었습니다"
    if len(report) > MAX_REPORT:
        return None, f"요약이 {MAX_REPORT}자를 넘습니다"
    for pattern, what in _FORBIDDEN:
        if pattern.search(report):
            return None, f"요약에 {what}이(가) 있습니다"
    sections, reason = _sections(report)
    if reason:
        return None, reason
    glance, points, features, impact = sections
    if not glance.strip() or len(glance.strip()) > MAX_GLANCE:
        return None, f"'한눈에 보기'는 1~{MAX_GLANCE}자여야 합니다"
    count = sum(1 for line in points.splitlines() if _ITEM.match(line))
    if not KEY_POINTS[0] <= count <= KEY_POINTS[1]:
        return None, f"'핵심 내용'은 목록 {KEY_POINTS[0]}~{KEY_POINTS[1]}개여야 합니다"
    if not any(line.startswith("### ") for line in features.splitlines()):
        return None, "'기능별 설계'에 기능 소제목(###)이 없습니다"
    if not impact.strip():
        return None, "'영향 범위와 확인 사항'이 비었습니다"
    return report, None


def _sections(report: str) -> tuple[list[str], str | None]:
    """`##` 절 4개의 본문. 앞에 다른 글이 있거나, 절 이름·순서가 틀리거나, 다른 수준 제목이 있으면 이유."""
    names: list[str] = []
    bodies: list[list[str]] = []
    for line in report.splitlines():
        match = _HEADING.match(line)
        if match and len(match.group(1)) == 2:
            names.append(match.group(2))
            bodies.append([])
            continue
        if match and not (len(match.group(1)) == 3 and len(names) == 3):
            return [], "요약에 정해진 절 밖의 제목이 있습니다"
        if not bodies:
            if line.strip():
                return [], "요약은 '## 한눈에 보기'로 시작해야 합니다"
            continue
        bodies[-1].append(line)
    if tuple(names) not in HEADINGS.values():
        return [], "요약의 절 이름·순서가 정해진 4절과 다릅니다"
    return ["\n".join(body) for body in bodies], None


def demote(report: str) -> str:
    """요약을 다른 문서 안에 넣을 때 제목을 한 단계 내린다(## → ###)."""
    return "\n".join(f"#{line}" if _HEADING.match(line) else line for line in report.splitlines())
