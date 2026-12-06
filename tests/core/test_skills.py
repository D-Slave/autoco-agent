"""스킬 공통 검사(경로·확장자·크기·머리말), 해시, 프롬프트 합치기 순서."""

from __future__ import annotations

import pytest

from autoco_agent.core.skills import (
    FILE_LIMIT,
    FINAL_RULES,
    MAX_FILES,
    FrozenSkill,
    SkillError,
    SkillFile,
    classify,
    compose_system_prompt,
    content_hash,
    decode_text,
    parse_skill,
    unavailable_reason,
)

SKILL_MD = "---\nname: API 점검\ndescription: API 설계를 점검한다\n---\n\n# 점검\n\n본문\n"


def rule_of(files: list[SkillFile], fallback: str = "folder") -> tuple[str, str]:
    with pytest.raises(SkillError) as info:
        parse_skill(files, fallback)
    return info.value.code, info.value.rule


def test_parse_reads_frontmatter_and_sorts_files() -> None:
    parsed = parse_skill(
        [SkillFile("refs/b.md", "b"), SkillFile("SKILL.md", SKILL_MD), SkillFile("a.md", "a")], "folder"
    )
    assert (parsed.name, parsed.description) == ("API 점검", "API 설계를 점검한다")
    assert [f.path for f in parsed.files] == ["SKILL.md", "a.md", "refs/b.md"]
    assert len(parsed.content_hash) == 64
    assert parsed.content_hash == content_hash(reversed(parsed.files))


def test_fallback_name_and_first_paragraph() -> None:
    parsed = parse_skill([SkillFile("SKILL.md", "# 제목\n\n첫 문단\n둘째 줄\n\n다음 문단")], "my-skill")
    assert parsed.name == "my-skill"
    assert parsed.description == "첫 문단 둘째 줄"


def test_name_is_single_line_and_capped() -> None:
    text = '---\nname: "a\\n## 가짜 머리\\x07"\ndescription: ' + "x" * 900 + "\n---\n"
    parsed = parse_skill([SkillFile("SKILL.md", text)], "f")
    assert "\n" not in parsed.name and "\x07" not in parsed.name
    assert len(parsed.description) == 500


@pytest.mark.parametrize(
    ("path", "rule"),
    [
        ("../x.md", "PATH"),
        ("/etc/x.md", "PATH"),
        ("a//b.md", "PATH"),
        ("a\\b.md", "PATH"),
        ("C:/x.md", "PATH"),
        (".hidden/x.md", "HIDDEN"),
        ("a/.x.md", "HIDDEN"),
        ("run.sh", "EXTENSION"),
        ("a/b/c/d/e.md", "PATH"),
    ],
)
def test_bad_paths(path: str, rule: str) -> None:
    assert rule_of([SkillFile("SKILL.md", "x"), SkillFile(path, "y")]) == ("SKILL_INVALID", rule)


def test_classify_marks_non_markdown_as_skipped() -> None:
    assert classify("refs/a.md") is None
    assert classify("scripts/run.py") == "NOT_MARKDOWN"
    with pytest.raises(SkillError):
        classify("../a.md")


def test_case_only_duplicates_and_missing_skill_md() -> None:
    assert rule_of([SkillFile("SKILL.md", "x"), SkillFile("a.md", "1"), SkillFile("A.md", "2")]) == (
        "SKILL_INVALID",
        "DUPLICATE",
    )
    assert rule_of([SkillFile("skill.md", "x")]) == ("SKILL_INVALID", "SKILL_MD_MISSING")


def test_content_rules() -> None:
    assert rule_of([SkillFile("SKILL.md", "a\x00b")]) == ("SKILL_INVALID", "NUL")
    assert rule_of([SkillFile("SKILL.md", "x" * (FILE_LIMIT + 1))]) == ("SKILL_TOO_LARGE", "FILE_SIZE")
    many = [SkillFile("SKILL.md", "x")] + [SkillFile(f"r{i}.md", "y") for i in range(MAX_FILES)]
    assert rule_of(many) == ("SKILL_TOO_LARGE", "FILE_COUNT")
    big = [SkillFile("SKILL.md", "x")] + [SkillFile(f"r{i}.md", "y" * 60_000) for i in range(5)]
    assert rule_of(big) == ("SKILL_TOO_LARGE", "SKILL_SIZE")
    with pytest.raises(SkillError) as info:
        decode_text(b"\xff\xfe")
    assert info.value.rule == "ENCODING"
    assert decode_text("\ufeff본문".encode()) == "본문"


@pytest.mark.parametrize(
    "front",
    [
        "---\nname: [unclosed\n---\n",
        "---\n- a\n- b\n---\n",
        "---\nname: x\n",  # 닫는 줄 없음
        "---\n!!python/object/apply:os.system ['echo']\n---\n",
    ],
)
def test_bad_frontmatter(front: str) -> None:
    assert rule_of([SkillFile("SKILL.md", front + "본문")]) == ("SKILL_INVALID", "FRONTMATTER")


def _frozen(name: str, kind: str, source: dict[str, str], files: list[SkillFile]) -> FrozenSkill:
    return FrozenSkill("a" * 32, name, kind, source, "h" * 64, tuple(files))


def test_compose_order_and_fixed_rules_last() -> None:
    first = _frozen(
        "첫째",
        "GITHUB",
        {"repo": "octo/skills", "commitSha": "0123456789abcdef0123456789abcdef01234567"},
        [SkillFile("SKILL.md", SKILL_MD), SkillFile("refs/a.md", "참고 A")],
    )
    second = _frozen("둘째\n## 끼워 넣기", "UPLOAD", {}, [SkillFile("SKILL.md", "둘째 본문")])
    text = compose_system_prompt("내장 스킬", [first, second])
    assert text.startswith("내장 스킬\n\n## 추가 지침: 첫째 (출처: GitHub octo/skills@0123456)")
    assert text.index("첫째") < text.index("### refs/a.md") < text.index("둘째 본문")
    assert "## 추가 지침: 둘째 ## 끼워 넣기 (출처: 내 파일)" in text
    assert "name: API 점검" not in text  # 머리말은 뗀다
    assert text.rstrip().endswith(FINAL_RULES.rstrip())


def test_unavailable_reasons() -> None:
    base = {
        "exists": True,
        "enabled": True,
        "source_kind": "GITHUB",
        "stages": ["design", "implement"],
        "trusted_stages": [],
        "stage": "design",
        "needs_trust": False,
    }
    assert unavailable_reason(**base) is None  # type: ignore[arg-type]
    assert unavailable_reason(**{**base, "exists": False}) == "MISSING"  # type: ignore[arg-type]
    assert unavailable_reason(**{**base, "enabled": False}) == "DISABLED"  # type: ignore[arg-type]
    assert unavailable_reason(**{**base, "stage": "test"}) == "STAGE"  # type: ignore[arg-type]
    write = {**base, "stage": "implement", "needs_trust": True}
    assert unavailable_reason(**write) == "UNTRUSTED"  # type: ignore[arg-type]
    assert unavailable_reason(**{**write, "trusted_stages": ["implement"]}) is None  # type: ignore[arg-type]
    assert unavailable_reason(**{**write, "source_kind": "UPLOAD"}) is None  # type: ignore[arg-type]
