"""marketplace.json 읽기: 지원·미지원 소스, 플러그인 안 스킬 위치."""

from __future__ import annotations

import pytest

from autoco_agent.core.marketplace import (
    MarketplaceInvalid,
    collection_skill_paths,
    parse_marketplace,
    plugin_skill_paths,
)

SHA = "a" * 40


def test_sources() -> None:
    name, plugins = parse_marketplace(
        {
            "name": "m",
            "plugins": [
                {"name": "root", "source": "./"},
                {
                    "name": "sub",
                    "source": {"source": "git-subdir", "url": "octo/mono", "path": "tools/p", "sha": SHA},
                },
                {
                    "name": "sub-url",
                    "source": {"source": "git-subdir", "url": "https://example.invalid/x.git", "path": "p"},
                },
                {"name": "gh-ref", "source": {"source": "github", "repo": "octo/p", "ref": "v1.0"}},
                {"name": "gh-bad-ref", "source": {"source": "github", "repo": "octo/p", "ref": "../x"}},
                {"name": "archive", "source": {"source": "archive", "url": "x"}},
                {"name": "mystery", "source": {"source": "svn"}},
                {"name": "plain", "source": "octo/p"},
                {"source": "./no-name"},
                "not an object",
            ],
        }
    )
    assert name == "m"
    got = {p.name: (p.supported, p.reason, p.repo, p.ref, p.sha, p.dir) for p in plugins}
    assert got == {
        "root": (True, None, None, None, None, ""),
        "sub": (True, None, "octo/mono", None, SHA, "tools/p"),
        "sub-url": (False, "URL", None, None, None, ""),
        "gh-ref": (True, None, "octo/p", "v1.0", None, ""),
        "gh-bad-ref": (False, "INVALID", None, None, None, ""),
        "archive": (False, "ARCHIVE", None, None, None, ""),
        "mystery": (False, "UNKNOWN", None, None, None, ""),
        "plain": (False, "INVALID", None, None, None, ""),
    }


@pytest.mark.parametrize(
    "data",
    [
        [],
        {"name": "m"},
        {"plugins": []},
        {"name": "", "plugins": []},
        {"name": "m", "plugins": [], "metadata": {"pluginRoot": "../x"}},
    ],
)
def test_invalid(data: object) -> None:
    with pytest.raises(MarketplaceInvalid):
        parse_marketplace(data)


def test_skill_paths() -> None:
    tree = [
        "p/skills/a/SKILL.md",
        "p/skills/a/refs/x.md",
        "p/skills/.h/SKILL.md",
        "p/skills/b/c/SKILL.md",
        "skills/z/SKILL.md",
    ]
    assert plugin_skill_paths(tree, "p") == ["p/skills/a/SKILL.md"]
    assert plugin_skill_paths(tree, "") == ["skills/z/SKILL.md"]
    assert collection_skill_paths(["x/SKILL.md", "skills/y/SKILL.md", ".g/SKILL.md", "SKILL.md"]) == [
        "skills/y/SKILL.md",
        "x/SKILL.md",
    ]


def test_plugin_skills_paths_pick_their_own_skills() -> None:
    """공식 `anthropics/skills` 모양: 플러그인 여럿이 `./`를 쓰고 `skills`에 스킬 폴더를 나눠 적는다."""
    _, plugins = parse_marketplace(
        {
            "name": "anthropic-agent-skills",
            "plugins": [
                {
                    "name": "document-skills",
                    "source": "./",
                    "strict": False,
                    "skills": ["./skills/xlsx", "./skills/pdf"],
                },
                {"name": "one", "source": "./", "skills": "./skills/claude-api"},
                {"name": "folder", "source": "./tools", "skills": ["./more"]},
                {
                    "name": "bad",
                    "source": "./",
                    "skills": [
                        "../x",
                        "/abs",
                        "skills/nodot",
                        "./.hidden",
                        3,
                        "./skills/xlsx",
                        "./skills/xlsx",
                    ],
                },
                {"name": "plain", "source": "./tools"},
            ],
        }
    )
    by_name = {p.name: p for p in plugins}
    assert by_name["document-skills"].skill_dirs == ("skills/xlsx", "skills/pdf")
    assert by_name["one"].skill_dirs == ("skills/claude-api",)
    assert by_name["bad"].skill_dirs == ("skills/xlsx",)
    assert by_name["plain"].skill_dirs is None

    tree = [
        "skills/xlsx/SKILL.md",
        "skills/xlsx/scripts/a.py",
        "skills/pdf/SKILL.md",
        "skills/docx/SKILL.md",
        "skills/claude-api/SKILL.md",
        "tools/more/a/SKILL.md",
        "tools/more/b/SKILL.md",
        "tools/skills/c/SKILL.md",
    ]
    doc = by_name["document-skills"]
    assert plugin_skill_paths(tree, doc.dir, doc.skill_dirs) == [
        "skills/pdf/SKILL.md",
        "skills/xlsx/SKILL.md",
    ]
    one = by_name["one"]
    assert plugin_skill_paths(tree, one.dir, one.skill_dirs) == ["skills/claude-api/SKILL.md"]
    # 스킬 폴더를 담은 폴더도 받는다. `skills`가 있으면 표준 배치(tools/skills)는 보지 않는다
    folder = by_name["folder"]
    assert plugin_skill_paths(tree, folder.dir, folder.skill_dirs) == [
        "tools/more/a/SKILL.md",
        "tools/more/b/SKILL.md",
    ]
    plain = by_name["plain"]
    assert plugin_skill_paths(tree, plain.dir, plain.skill_dirs) == ["tools/skills/c/SKILL.md"]
