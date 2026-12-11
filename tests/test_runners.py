"""실행기 등록부(설계 P3 2장): 흩어져 있던 값이 그대로 모였는지, 노드·환경 점검이 등록부를 쓰는지."""

from __future__ import annotations

from pathlib import Path
from typing import Any, get_args

import pytest

from autoco_agent.config import Settings
from autoco_agent.nodes import ai_design, ai_implement, ai_review, readonly
from autoco_agent.runtime import runners
from autoco_agent.runtime.claude import CLAUDE_HOSTS, CLAUDE_PASS_ENV, MIN_CLAUDE_VERSION, ModelRun
from autoco_agent.runtime.codex import CODEX_HOSTS
from autoco_agent.runtime.environment import EnvironmentProbe
from autoco_agent.runtime.runners import RUNNER_IDS, RUNNER_TITLES, RUNNERS, RunnerId, get_runner


def test_registry_matches_runner_literal() -> None:
    assert tuple(RUNNERS) == get_args(RunnerId) == RUNNER_IDS == ("claude", "codex")
    assert RUNNER_TITLES == ["Claude", "Codex"]


@pytest.mark.parametrize(
    "params", [ai_design.ParamsV1, ai_design.Params, ai_implement.Params, ai_review.Params]
)
def test_ai_nodes_offer_registered_runners(params: Any) -> None:
    schema = params.model_json_schema()["properties"]["runner"]
    assert schema["enum"] == list(RUNNER_IDS)
    assert schema["x-enum-titles"] == RUNNER_TITLES
    assert schema["default"] == "claude"


def test_values_are_the_same_as_before() -> None:
    claude, codex = get_runner("claude"), get_runner("codex")
    assert claude.hosts == CLAUDE_HOSTS == ("api.anthropic.com",)
    assert codex.hosts == CODEX_HOSTS
    assert claude.probe_env == CLAUDE_PASS_ENV
    assert codex.probe_env == ("CODEX_HOME",)
    assert claude.min_version == MIN_CLAUDE_VERSION and codex.min_version is None
    assert claude.readonly_in_box and not codex.readonly_in_box
    assert claude.usage_cost and not codex.usage_cost
    assert all(spec.readonly and spec.sandbox_write and spec.usage_tokens for spec in RUNNERS.values())
    assert (claude.fix_login, claude.fix_update, codex.fix_login, codex.fix_update) == (
        "claude",
        "claude update",
        "codex login",
        None,
    )


def test_too_old() -> None:
    claude, codex = get_runner("claude"), get_runner("codex")
    assert claude.too_old((2, 1, 247)) is True
    assert claude.too_old(MIN_CLAUDE_VERSION) is False
    assert claude.too_old(None) is None
    assert codex.too_old((0, 0, 1)) is None


def test_models_are_valid_model_names() -> None:
    import re

    for spec in RUNNERS.values():
        for choice in spec.models:
            assert re.fullmatch(ai_design.MODEL_PATTERN, choice.id), choice
    assert [m.id for m in get_runner("claude").models] == ["opus", "sonnet", "haiku"]


def test_environment_checks_come_from_registry(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, claude_command="my-claude", codex_command="my-codex")
    tools = EnvironmentProbe(settings).tools()
    assert [t.name for t in tools] == ["claude", "codex", "gh", "git"]
    claude, codex = tools[0], tools[1]
    # 실행기는 하나 이상 준비되면 된다: 하나하나는 필수가 아니고 runner로 표시한다(설계 P3 2장)
    assert (claude.command, claude.required, claude.runner, claude.login_args) == (
        "my-claude",
        False,
        True,
        ["auth", "status", "--json"],
    )
    assert (codex.command, codex.required, codex.runner) == ("my-codex", False, True)
    assert not any(t.runner for t in tools[2:]) and all(t.required for t in tools[2:])
    assert claude.pass_env == CLAUDE_PASS_ENV and codex.pass_env == ("CODEX_HOME",)


class _Calls:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def fake(self, name: str) -> Any:
        async def run(ctx: Any, prompt: str, schema: Any, system: Any, model: str, **kwargs: Any) -> ModelRun:
            self.calls.append((name, kwargs))
            return ModelRun(output={})

        return run


async def test_registry_runs_dispatch_like_before(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _Calls()
    monkeypatch.setattr(runners, "run_claude", calls.fake("claude"))
    monkeypatch.setattr(runners, "run_codex", calls.fake("codex"))
    claude, codex = get_runner("claude"), get_runner("codex")
    system = Path("skill.md")

    await claude.run(None, "p", {}, system, "")  # type: ignore[arg-type]
    await claude.run(None, "p", {}, system, "", write=True, max_turns=7)  # type: ignore[arg-type]
    await codex.run(None, "p", {}, system, "")  # type: ignore[arg-type]
    await codex.run(None, "p", {}, system, "", write=True, max_turns=7)  # type: ignore[arg-type]

    assert calls.calls[0] == ("claude", {"sandbox": None})
    assert calls.calls[1] == ("claude", {"tools": runners.WRITE_TOOLS, "sandbox": None, "max_turns": 7})
    assert calls.calls[2] == ("codex", {"write": False, "sandbox": None})
    assert calls.calls[3] == ("codex", {"write": True, "sandbox": None})


async def test_readonly_codex_skips_outer_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _Calls()
    monkeypatch.setattr(runners, "run_codex", calls.fake("codex"))

    async def no_status(_path: str) -> Any:
        raise AssertionError("Codex 읽기 전용은 바깥 샌드박스를 보지 않는다")

    monkeypatch.setattr(readonly, "current_status", no_status)
    await readonly.run_readonly(None, "codex", "p", {}, Path("s.md"), "m")  # type: ignore[arg-type]
    assert calls.calls == [("codex", {"write": False, "sandbox": None})]
