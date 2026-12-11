"""읽기 전용 모델 실행(`ai.design`·`ai.review`) 공통(설계 P1 4장 표).

- 실행기 등록부(`runtime.runners`)의 `readonly_in_box`가 참이면(Claude) 샌드박스를 쓸 수 있을 때 바깥 샌드박스 안에서
  돌린다(비밀 경로 읽기 막기, 레포 쓰기 막기, 바깥 연결은 그 실행기의 `hosts`만). 쓸 수 없으면 P0처럼 읽기 전용 도구만으로.
- 거짓이면(Codex) 자체 읽기 전용 샌드박스로만(바깥 샌드박스와 겹치면 시작하지 못할 수 있다).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from autoco_agent.runtime.claude import ModelRun
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.runners import get_runner
from autoco_agent.runtime.sandbox import current_status, sandbox_session


async def run_readonly(
    ctx: StepContext, runner: str, prompt: str, schema: dict[str, Any], system: Path, model: str
) -> ModelRun:
    spec = get_runner(runner)
    if not spec.readonly_in_box:
        return await spec.run(ctx, prompt, schema, system, model)
    status = await current_status(ctx.settings.child_path)
    if not status.available:
        ctx.log("worker", "샌드박스를 쓸 수 없어 읽기 전용 도구만으로 돌립니다")
        return await spec.run(ctx, prompt, schema, system, model)
    async with sandbox_session(
        work_dir=ctx.work_dir,
        step_tmp=ctx.work_dir / "steps" / ctx.step_id,
        home=Path.home(),
        data_dir=ctx.settings.data_dir,
        allowed_hosts=spec.hosts,
        deny_write=(ctx.work_dir / "repo", ctx.work_dir / "prompts"),
        extra_write=ctx.settings.sandbox_extra_write,
    ) as box:
        return await spec.run(ctx, prompt, schema, system, model, sandbox=box)
