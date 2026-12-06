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
