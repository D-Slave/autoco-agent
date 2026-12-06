"""읽기 전용 모델 실행(`ai.design`·`ai.review`) 공통(설계 P1 4장 표).

- Claude: 샌드박스를 쓸 수 있으면 바깥 샌드박스 안에서 돌린다(비밀 경로 읽기 막기, 레포 쓰기 막기, 바깥 연결은 모델 API만).
  쓸 수 없으면 P0처럼 읽기 전용 도구만으로 돌린다.
- Codex: 자체 읽기 전용 샌드박스로만(바깥 샌드박스와 겹치면 시작하지 못할 수 있다).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from autoco_agent.runtime.claude import CLAUDE_HOSTS, ModelRun, run_claude
from autoco_agent.runtime.codex import run_codex
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.sandbox import current_status, sandbox_session


async def run_readonly(
    ctx: StepContext, runner: str, prompt: str, schema: dict[str, Any], system: Path, model: str
) -> ModelRun:
    if runner == "codex":
        return await run_codex(ctx, prompt, schema, system, model)
    status = await current_status(ctx.settings.child_path)
    if not status.available:
        ctx.log("worker", "샌드박스를 쓸 수 없어 읽기 전용 도구만으로 돌립니다")
        return await run_claude(ctx, prompt, schema, system, model)
    async with sandbox_session(
        work_dir=ctx.work_dir,
        step_tmp=ctx.work_dir / "steps" / ctx.step_id,
        home=Path.home(),
        data_dir=ctx.settings.data_dir,
        allowed_hosts=CLAUDE_HOSTS,
        deny_write=(ctx.work_dir / "repo", ctx.work_dir / "prompts"),
        extra_write=ctx.settings.sandbox_extra_write,
    ) as box:
        return await run_claude(ctx, prompt, schema, system, model, sandbox=box)
