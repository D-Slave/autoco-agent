"""실행기(설계 6장): DB에 있는 실행을 asyncio 작업으로 돌린다.

- 단계 = 노드 하나. 입력이 모두 준비된 단계부터, 동시에 `concurrency`개까지.
- 서버 재시작: RUNNING이던 단계는 다시 해도 되는 노드면 PENDING, 아니면 FAILED(INTERRUPTED). WAITING_HUMAN은 그대로.
- 취소: 도는 단계의 asyncio 작업을 취소한다(프로세스 실행기가 자식 프로세스 그룹을 멈춘다) → CANCELLED.
- 서버를 끌 때는 단계를 취소하되 상태를 바꾸지 않는다(다음 시작 때 재시작 규칙).
- 단계 작업이 어떻게 끝나든(첫 await 전 취소, 노드·결과 저장 중 예외 포함) 작업 완료 콜백이 `_tasks`를 비우고
  단계를 끝 상태로 바꾼다(RUNNING으로 남지 않게). 예상 못 한 예외는 FAILED(INTERNAL, 고정 문구).
- 갑자기 죽은 뒤 다시 켜지면, 단계가 기록해 둔 자식 프로세스 그룹이 아직 남아 있고 우리 것으로 보이면 먼저 멈춘다.
- 단계 출력은 저장하기 전에 가린다(토큰 모양·알려 준 비밀값). 뒤 노드(예: 설계 PR 커밋)도 가린 값을 받는다.
- 단계별 로그 수는 메모리에서 센다(단계 시작·복구 때 DB에서 한 번 읽는다).
- 갈래·되돌림(설계 P1 3장): 노드마다 가장 큰 회차 단계가 "현재 단계"다. 채우지 않은 갈래 뒤 단계는 SKIPPED(번짐).
  되돌림 포트를 채우면 반복 구간 단계의 새 회차를 만들고, 상한을 넘으면 FAILED(LOOP_LIMIT).
  받을 곳 없는 되돌림 지적은 FAILED(FEEDBACK_UNHANDLED)(사람 노드는 P0처럼 반려).
상태 규칙(전이·도출)은 core.run_state에 있다. 여기는 저장·알림·작업만 한다.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine

from autoco_agent.config import Settings
from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.graph import Graph
from autoco_agent.core.ports import PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeRegistry, NodeResult, Succeeded, WaitHuman
from autoco_agent.core.run_state import (
    TERMINAL_RUN,
    RunStatus,
    StepStatus,
    branch_skips,
    cancel_targets,
    check_transition,
    derive_run_status,
    ready_steps,
    recover_step,
    skip_remaining,
)
from autoco_agent.core.skills import FrozenSkill
from autoco_agent.db import budget
from autoco_agent.db import runs as repo
from autoco_agent.db import skills as skills_repo
from autoco_agent.db.models import RunRow, StepRow, utcnow
from autoco_agent.runtime.cleanup import cleanup_work_dirs
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.events import EventHub
from autoco_agent.runtime.process import ProcessRecord, kill_orphan
from autoco_agent.runtime.scrub import Scrubber
from autoco_agent.runtime.usage_meter import UsageMeter
from autoco_agent.runtime.views import run_summary_json, step_json

log = logging.getLogger(__name__)

MAX_LOGS_PER_STEP = 5000
NOTE_LIMIT = 4000
BLOCKING = frozenset({StepStatus.FAILED, StepStatus.REJECTED, StepStatus.CANCELLED})


class StepNotWaiting(Exception):
    pass


class RunFinished(Exception):
    pass


class Executor:
    def __init__(self, settings: Settings, db: Engine, registry: NodeRegistry, hub: EventHub) -> None:
        self.settings = settings
        self.db = db
        self.registry = registry
        self.hub = hub
        self._tasks: dict[str, tuple[str, asyncio.Task[NodeResult]]] = {}  # step id → (run id, 작업)
        self._log_counts: dict[str, int] = {}  # step id → 남긴 로그 수(처음 쓸 때 DB에서 한 번 센다)
        self._meters: dict[str, UsageMeter] = {}  # step id → 도는 단계의 사용량 미터(설계 P5 3.1)
        self._budget_stops: dict[
            str, budget.Breach
        ] = {}  # step id → 실행 토큰 한도로 멈추는 단계(설계 P5 4.3)
        # 하루·한 달 한도의 알림 기준에 처음 닿으면 부른다(알림기가 받는다)
        self.on_budget_warning: Callable[[budget.Breach], None] | None = None
        self._wake = asyncio.Event()
        self._loop_task: asyncio.Task[None] | None = None
        self._cleanup_task: asyncio.Task[None] | None = None
        self._stopping = False

    # 시작·멈춤 ---------------------------------------------------------------------
    async def start(self) -> None:
        self._stopping = False
        self.recover()
        self._loop_task = asyncio.create_task(self._loop(), name="executor-loop")
        self._cleanup_task = asyncio.create_task(self._cleanup_loop(), name="executor-cleanup")
        self.wake()

    async def stop(self) -> None:
        self._stopping = True
        background = [t for t in (self._loop_task, self._cleanup_task) if t is not None]
        steps = [task for _, task in self._tasks.values()]
        pending: list[asyncio.Task[Any]] = [*steps, *background]
        for task in pending:
            task.cancel()
        for task in pending:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._tasks.clear()

    def wake(self) -> None:
        self._wake.set()

    async def idle(self, timeout: float = 10.0) -> None:
        """테스트용: 도는 단계가 없고 더 시작할 것도 없을 때까지 기다린다."""
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)
            if not self._tasks and not self._wake.is_set():
                return
        raise TimeoutError("executor did not become idle")

    # 재시작 -----------------------------------------------------------------------
    def recover(self) -> None:
        for run in repo.active_runs(self.db):
            for step in repo.current_steps(self.db, run.id):
                self._kill_orphans(run, step)
                self._recover_step(run, step)
            self._settle(run.id)
        self._log_counts.clear()  # 복구 로그용으로 센 값(다시 도는 단계는 처음 로그 때 DB에서 다시 센다)

    def _kill_orphans(self, run: RunRow, step: StepRow) -> None:
        """갑자기 죽은 서버가 남긴 이 단계의 자식 프로세스 그룹을 멈춘다(우리 것으로 보일 때만)."""
        if not step.processes_json:
            return
        try:
            records = json.loads(step.processes_json)
        except ValueError:
            records = []
        killed = 0
        for record in records if isinstance(records, list) else []:
            if isinstance(record, dict) and kill_orphan(record, self.settings.kill_grace_seconds):
                killed += 1
        repo.update_step(self.db, step.id, processes_json=None)
        if killed:
            self._log(
                run.id, step, "worker", f"서버가 갑자기 멈춰 남은 자식 프로세스 그룹 {killed}개를 멈췄습니다"
            )

    def _recover_step(self, run: RunRow, step: StepRow) -> None:
        definition = self.registry.get(step.node_type, step.type_version)
        retry_safe = definition is not None and definition.spec.retry_safe
        status, interrupted = recover_step(StepStatus(step.status), retry_safe)
        if status.value == step.status:
            return
        if interrupted:
            self._set_step(step, status, error_code=StepErrorCode.INTERRUPTED.value, finished_at=utcnow())
            self._log(
                run.id, step, "worker", "서버가 다시 시작돼 단계가 중단됐습니다(다시 하면 안 되는 노드)"
            )
            return
        self._set_step(step, status, started_at=None)
        self._log(run.id, step, "worker", "서버가 다시 시작돼 단계를 처음부터 다시 합니다")

    # 예약 루프 ----------------------------------------------------------------------
    async def _loop(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            try:
                self._schedule()
            except Exception:
                log.exception("scheduler error")

    def _schedule(self) -> None:
        for run in repo.active_runs(self.db):
            if run.cancel_requested:
                self._apply_cancel(run.id)
                continue
            self._start_ready(run)

    def _start_ready(self, run: RunRow) -> None:
        graph = Graph.model_validate(json.loads(run.graph_json))
        steps = {s.node_id: s for s in repo.current_steps(self.db, run.id)}
        if BLOCKING & {StepStatus(s.status) for s in steps.values()}:
            return
        steps = self._apply_branch_skips(graph, steps)
        statuses = {node_id: StepStatus(s.status) for node_id, s in steps.items()}
        for node_id in ready_steps(graph, statuses, _filled(steps), self._required_for(graph)):
            if len(self._tasks) >= self.settings.concurrency:
                return
            self._launch(run, graph, steps[node_id], steps)

    def _required_for(self, graph: Graph) -> Callable[[str, str], bool]:
        """(노드 id, 입력 포트) → 필수 입력인지(모르는 노드·포트는 필수로 본다)."""

        def required(node_id: str, port: str) -> bool:
            node = graph.node(node_id)
            definition = self.registry.get(node.type, node.type_version) if node is not None else None
            spec_port = definition.spec.input(port) if definition is not None else None
            return spec_port.required if spec_port is not None else True

        return required

    def _apply_branch_skips(self, graph: Graph, steps: dict[str, StepRow]) -> dict[str, StepRow]:
        """채우지 않은 갈래 때문에 돌 수 없는 PENDING 단계를 SKIPPED(skipped_branch)로 바꾼다."""
        statuses = {node_id: StepStatus(s.status) for node_id, s in steps.items()}
        for node_id in branch_skips(graph, statuses, _filled(steps), self._required_for(graph)):
            steps[node_id] = self._set_step(
                steps[node_id], StepStatus.SKIPPED, skipped_branch=True, finished_at=utcnow()
            )
        return steps

    def _launch(self, run: RunRow, graph: Graph, step: StepRow, steps: dict[str, StepRow]) -> None:
        if run.status == RunStatus.QUEUED.value:
            run = repo.update_run(self.db, run.id, status=RunStatus.RUNNING.value, started_at=utcnow())
            self._publish_run(run)
        elif run.status != RunStatus.RUNNING.value:
            run = repo.update_run(self.db, run.id, status=RunStatus.RUNNING.value)
            self._publish_run(run)
        step = self._set_step(
            step, StepStatus.RUNNING, attempt=step.attempt + 1, started_at=utcnow(), wait_message=None
        )
        inputs = self._inputs_for(graph, step.node_id, steps)
        task = asyncio.create_task(self._run_step(run, graph, step, inputs), name=f"step-{step.id}")
        self._tasks[step.id] = (run.id, task)
        # 첫 await 전에 취소돼 코루틴 몸통이 한 줄도 돌지 않아도 완료 콜백은 반드시 불린다
        task.add_done_callback(functools.partial(self._step_done, run.id, step.id))

    def _inputs_for(self, graph: Graph, node_id: str, steps: dict[str, StepRow]) -> dict[str, Any]:
        inputs: dict[str, Any] = {}
        for edge in graph.incoming(node_id):
            source = steps[edge.source.node]
            outputs = json.loads(source.outputs_json) if source.outputs_json else {}
            inputs[edge.target.port] = outputs.get(edge.source.port)
        step = steps[node_id]
        if step.loop_inputs_json:
            inputs.update(json.loads(step.loop_inputs_json))
        return inputs

    # 단계 실행 ---------------------------------------------------------------------
    async def _run_step(self, run: RunRow, graph: Graph, step: StepRow, inputs: dict[str, Any]) -> NodeResult:
        definition = self.registry.get(step.node_type, step.type_version)
        return await self._execute(run, graph, step, inputs, definition)

    def _step_done(self, run_id: str, step_id: str, task: asyncio.Task[NodeResult]) -> None:
        """단계 작업이 끝나면(성공·실패·취소·예외 모두) 불린다. 단계를 RUNNING으로 남기지 않는다."""
        self._tasks.pop(step_id, None)
        self._log_counts.pop(step_id, None)
        meter = self._meters.pop(step_id, None)
        usage = meter.snapshot() if meter is not None else None
        stopped = self._budget_stops.pop(step_id, None)
        if self._stopping:
            # 서버를 끄는 중: 상태는 다음 시작 때 재시작 규칙으로. 쓴 사용량은 지금 남긴다
            if usage is not None:
                self._write_usage(step_id, usage)
            return
        try:
            if task.cancelled() and stopped is not None:
                self._apply_result(
                    run_id, step_id, Failed(StepErrorCode.BUDGET_EXCEEDED, stopped.text()), usage
                )
                return
            if task.cancelled():
                self._finish_cancelled(run_id, step_id, usage)
                return
            error = task.exception()
            if error is not None:
                log.error("step task failed: %s", type(error).__name__)
                self._fail_internal(run_id, step_id, usage)
                return
            self._apply_result(run_id, step_id, task.result(), usage)
        except Exception as exc:
            log.error("could not record step result: %s", type(exc).__name__)
            self._fail_internal(run_id, step_id, usage)
        finally:
            if usage is not None:
                self._watch_budget()

    def _write_usage(self, step_id: str, usage: dict[str, Any]) -> bool:
        try:
            repo.update_step(self.db, step_id, usage_json=json.dumps(usage))
        except Exception as exc:
            log.error("could not record step usage: %s", type(exc).__name__)
            return False
        return True

    def _flush_usage(self, step_id: str, usage: dict[str, Any]) -> None:
        """도는 단계의 사용량을 적는다(미터가 몇 초마다 부른다). 실패해도 모델 실행은 이어 간다.

        적은 뒤 실행 한 번 토큰 한도를 보고, 닿았으면 그 단계 작업을 멈춘다(끝날 때 FAILED(BUDGET_EXCEEDED)).
        """
        if not self._write_usage(step_id, usage) or self._stopping:
            return
        entry = self._tasks.get(step_id)
        if entry is not None and step_id not in self._budget_stops:
            run_id, task = entry
            try:
                limits, _ = budget.load_limits(self.db)
                breach = budget.check_run_tokens(self.db, run_id, limits)
            except Exception as exc:
                log.error("could not check budget: %s", type(exc).__name__)
                breach = None
            if breach is not None:
                self._budget_stops[step_id] = breach
                task.cancel()
        self._watch_budget()

    def _watch_budget(self) -> None:
        """하루·한 달 한도의 알림 기준(기본 80%)에 처음 닿았으면 알린다(그 날·그 달에 한 번)."""
        if self.on_budget_warning is None:
            return
        try:
            warnings = budget.new_warnings(self.db, utcnow())
        except Exception as exc:
            log.error("could not check budget warning: %s", type(exc).__name__)
            return
        for breach in warnings:
            self.on_budget_warning(breach)

    def _fail_internal(self, run_id: str, step_id: str, usage: dict[str, Any] | None = None) -> None:
        """결과를 저장하다 예외가 나도 단계를 FAILED(INTERNAL, 고정 문구)로 끝내고 실행을 정리한다."""
        try:
            step = repo.get_step(self.db, step_id)
            if step is not None and step.status == StepStatus.RUNNING.value:
                updated = repo.update_step(
                    self.db,
                    step_id,
                    status=StepStatus.FAILED.value,
                    error_code=StepErrorCode.INTERNAL.value,
                    error_detail=None,
                    outputs_json=None,
                    usage_json=json.dumps(usage) if usage is not None else step.usage_json,
                    processes_json=None,
                    finished_at=utcnow(),
                )
                repo.add_event(self.db, run_id, step_id, "step", {"step": step_json(updated)})
                self.hub.notify(run_id)
            self._settle(run_id)
        except Exception as exc:
            log.error("could not mark step failed: %s", type(exc).__name__)
        finally:
            self.wake()

    async def _execute(
        self,
        run: RunRow,
        graph: Graph,
        step: StepRow,
        inputs: dict[str, Any],
        definition: NodeDefinition | None,
    ) -> NodeResult:
        node = graph.node(step.node_id)
        if definition is None or node is None:
            return Failed(StepErrorCode.INVALID_INPUT, "등록되지 않은 노드입니다")
        try:
            params: BaseModel = definition.spec.params_model.model_validate(node.params)
        except ValidationError:
            return Failed(StepErrorCode.INVALID_INPUT, "노드 속성이 올바르지 않습니다")
        if definition.spec.uses_model:
            # 모델 단계를 시작하기 전: 실행 한 번·하루·한 달 한도 중 하나라도 닿았으면 프로세스를 띄우지 않는다
            breach = budget.check(self.db, utcnow(), run_id=run.id)
            if breach is not None:
                return Failed(StepErrorCode.BUDGET_EXCEEDED, breach.text())
        ctx = self._context(run, step, definition)
        timeout = self.settings.timeout_override_seconds or definition.spec.timeout_seconds
        try:
            result = await asyncio.wait_for(definition.execute(ctx, params, inputs), timeout)
            return scrub_result(result, ctx.scrubber)
        except TimeoutError:
            return Failed(StepErrorCode.TIMEOUT)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error("node %s failed: %s", step.node_type, type(exc).__name__)
            return Failed(StepErrorCode.INTERNAL)
        finally:
            await ctx.processes.kill_all()

    def _context(self, run: RunRow, step: StepRow, definition: NodeDefinition) -> StepContext:
        work_dir = self.settings.runs_dir / run.id
        work_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

        def sink(kind: str, text: str, extra: dict[str, Any]) -> None:
            self._log(run.id, step, kind, text, tool=extra.get("tool"), is_error=bool(extra.get("isError")))

        meter = UsageMeter(
            _usage_of(step),
            on_flush=functools.partial(self._flush_usage, step.id),
            interval=self.settings.usage_flush_seconds,
        )
        self._meters[step.id] = meter
        ctx = StepContext(
            settings=self.settings,
            run_id=run.id,
            step_id=step.id,
            node_id=step.node_id,
            work_dir=work_dir,
            run_inputs=json.loads(run.inputs_json),
            permissions=definition.spec.permissions,
            _sink=sink,
            skills=self._frozen_skills(run.id, step.node_id, definition),
            _wait=functools.partial(self._running_wait, step.id),
            usage=meter,
        )
        ctx.processes.grace = self.settings.kill_grace_seconds
        ctx.processes.on_change = functools.partial(self._record_processes, step.id)
        return ctx

    def _frozen_skills(
        self, run_id: str, node_id: str, definition: NodeDefinition
    ) -> tuple[FrozenSkill, ...]:
        """실행 때 고정한 이 노드의 스킬 사본(재시작·다시 시도도 이것만 쓴다)."""
        if definition.spec.skill_stage is None:
            return ()
        rows = skills_repo.run_skills_of(self.db, [run_id], node_id)
        return tuple(skills_repo.frozen_from_run(row) for row in rows)

    def _running_wait(self, step_id: str, text: str | None) -> None:
        """도는 단계의 기다리는 안내를 바꾼다(같은 글이면 사건을 남기지 않는다)."""
        current = repo.get_step(self.db, step_id)
        if current is None or current.status != StepStatus.RUNNING.value or current.wait_message == text:
            return
        self._set_step(current, StepStatus.RUNNING, wait_message=text)

    def _record_processes(self, step_id: str, records: list[ProcessRecord]) -> None:
        repo.update_step(self.db, step_id, processes_json=json.dumps(records) if records else None)

    def _apply_result(
        self, run_id: str, step_id: str, result: NodeResult, metered: dict[str, Any] | None = None
    ) -> None:
        """`metered`: 미터가 센 단계 사용량. 있으면 그것을(이어받은 값·실패한 호출 포함), 없으면 노드가 준 값을 남긴다."""
        step = repo.get_step(self.db, step_id)
        if step is None or step.status != StepStatus.RUNNING.value:
            return
        if isinstance(result, Succeeded):
            chosen = metered or result.usage
            usage = json.dumps(chosen) if chosen else None
            route = self._route(run_id, step, result.outputs)
            fields: dict[str, Any] = {
                "outputs_json": json.dumps(result.outputs, ensure_ascii=False),
                "usage_json": usage,
                "finished_at": utcnow(),
            }
            if route.failure is not None:
                self._set_step(step, StepStatus.FAILED, error_code=route.failure.value, **fields)
            else:
                updated = self._set_step(step, StepStatus.SUCCEEDED, **fields)
                self._start_loop(run_id, updated, route)
        elif isinstance(result, WaitHuman):
            self._set_step(step, StepStatus.WAITING_HUMAN, wait_message=result.message)
        else:
            self._set_step(
                step,
                StepStatus.FAILED,
                error_code=result.code.value,
                error_detail=result.detail,
                finished_at=utcnow(),
                **_usage_field(metered),
            )
        self._settle(run_id)
        self.wake()

    def _finish_cancelled(self, run_id: str, step_id: str, usage: dict[str, Any] | None = None) -> None:
        step = repo.get_step(self.db, step_id)
        if step is not None and step.status == StepStatus.RUNNING.value:
            self._set_step(
                step,
                StepStatus.CANCELLED,
                error_code=StepErrorCode.CANCELLED.value,
                finished_at=utcnow(),
                **_usage_field(usage),
            )
        self._settle(run_id)
        self.wake()

    # 실행 상태 정리 ------------------------------------------------------------------
    def _settle(self, run_id: str) -> None:
        run = repo.get_run(self.db, run_id)
        if run is None or run.status in {s.value for s in TERMINAL_RUN}:
            return
        if any(rid == run_id for rid, _ in self._tasks.values()):
            return
        graph = Graph.model_validate(json.loads(run.graph_json))
        current = {s.node_id: s for s in repo.current_steps(self.db, run_id)}
        blocked = bool(BLOCKING & {StepStatus(s.status) for s in current.values()})
        if not blocked and not run.cancel_requested:
            current = self._apply_branch_skips(graph, current)
        steps = list(current.values())
        statuses = {s.node_id: StepStatus(s.status) for s in steps}
        ready = ready_steps(graph, statuses, _filled(current), self._required_for(graph))
        if not blocked and not run.cancel_requested and ready:
            if run.status == RunStatus.WAITING_HUMAN.value:
                # 사람 결정(반려 되돌림 포함) 뒤 다시 돌 단계가 생겼다: 자리가 날 때까지도 실행은 진행 중이다
                self._publish_run(repo.update_run(self.db, run_id, status=RunStatus.RUNNING.value))
            return
        status = RunStatus.CANCELLED if run.cancel_requested else derive_run_status(statuses)
        if blocked or run.cancel_requested or status == RunStatus.SUCCEEDED:
            self._finalize(run, steps, status)
        elif status != RunStatus(run.status):
            self._publish_run(repo.update_run(self.db, run_id, status=status.value))

    def _finalize(self, run: RunRow, steps: list[StepRow], status: RunStatus) -> None:
        statuses = {s.node_id: StepStatus(s.status) for s in steps}
        changes = skip_remaining(statuses)
        changes.update(
            {n: StepStatus.CANCELLED for n, s in statuses.items() if s == StepStatus.WAITING_HUMAN}
        )
        for step in steps:
            target = changes.get(step.node_id)
            if target is not None:
                code = StepErrorCode.CANCELLED.value if target == StepStatus.CANCELLED else None
                self._set_step(step, target, error_code=code, finished_at=utcnow())
        updated = repo.update_run(self.db, run.id, status=status.value, finished_at=utcnow())
        self._publish_run(updated)

    # 취소 ---------------------------------------------------------------------------
    def cancel(self, run_id: str) -> RunRow:
        run = repo.get_run(self.db, run_id)
        if run is None:
            raise LookupError("run not found")
        if run.status in {s.value for s in TERMINAL_RUN}:
            raise RunFinished()
        run = repo.update_run(self.db, run_id, cancel_requested=True)
        self._publish_run(run)
        self._apply_cancel(run_id)
        return repo.get_run(self.db, run_id) or run

    def _apply_cancel(self, run_id: str) -> None:
        running = [task for rid, task in self._tasks.values() if rid == run_id]
        for task in running:
            task.cancel()
        steps = repo.current_steps(self.db, run_id)
        changes = cancel_targets({s.node_id: StepStatus(s.status) for s in steps})
        for step in steps:
            target = changes.get(step.node_id)
            if target is None or step.status == StepStatus.RUNNING.value:
                continue  # 도는 단계는 작업이 끝나며 CANCELLED가 된다
            code = StepErrorCode.CANCELLED.value if target == StepStatus.CANCELLED else None
            self._set_step(step, target, error_code=code, finished_at=utcnow())
        if not running:
            self._settle(run_id)

    # 사람 결정 ------------------------------------------------------------------------
    def decide(self, run_id: str, step_id: str, approved: bool, note: str) -> StepRow:
        step = repo.get_step(self.db, step_id)
        if step is None or step.run_id != run_id:
            raise LookupError("step not found")
        definition = self.registry.get(step.node_type, step.type_version)
        if step.status != StepStatus.WAITING_HUMAN.value or definition is None or definition.decide is None:
            raise StepNotWaiting()
        note = note[:NOTE_LIMIT]
        fields: dict[str, Any] = {
            "decision": "approved" if approved else "rejected",
            "decision_note": note,
            "finished_at": utcnow(),
        }
        outputs = definition.decide(approved, note)
        route = self._route(run_id, step, outputs)
        if approved:
            fields["outputs_json"] = json.dumps(outputs, ensure_ascii=False)
            if route.failure is not None:
                updated = self._set_step(step, StepStatus.FAILED, error_code=route.failure.value, **fields)
            else:
                updated = self._set_step(step, StepStatus.SUCCEEDED, **fields)
                self._start_loop(run_id, updated, route)
        elif route.body:
            # 반려를 되돌림으로 받는 흐름: 단계는 반려됨, 실행은 앞 노드로 돌아가 이어 간다
            fields["outputs_json"] = json.dumps(outputs, ensure_ascii=False)
            updated = self._set_step(step, StepStatus.REJECTED, **fields)
            self._start_loop(run_id, updated, route)
        else:
            # 받을 곳 없는 반려·상한을 넘은 반려는 P0처럼 실행을 반려로 끝낸다
            updated = self._set_step(step, StepStatus.REJECTED, **fields)
        self._settle(run_id)
        self.wake()
        return updated

    # 되돌림 ---------------------------------------------------------------------------
    def _route(self, run_id: str, step: StepRow, outputs: dict[str, Any]) -> _Route:
        """채운 출력 포트를 보고 되돌림을 할지, 상한·받을 곳 없음으로 멈출지 정한다."""
        run = repo.get_run(self.db, run_id)
        definition = self.registry.get(step.node_type, step.type_version)
        if run is None or definition is None:
            return _Route()
        graph = Graph.model_validate(json.loads(run.graph_json))
        used: dict[str, int] = json.loads(run.loops_json) if run.loops_json else {}
        body: set[str] = set()
        loop_inputs: dict[str, dict[str, Any]] = {}
        new_used = dict(used)
        for port_name, value in outputs.items():
            port = definition.spec.output(port_name)
            if port is None:
                continue
            loops = [
                (i, e)
                for i, e in graph.loop_edges()
                if e.source.node == step.node_id and e.source.port == port_name
            ]
            if loops:
                for index, edge in loops:
                    assert edge.loop is not None  # noqa: S101 - loop_edges가 고른 연결
                    if used.get(str(index), 0) >= edge.loop.max_iterations:
                        return _Route(failure=StepErrorCode.LOOP_LIMIT)
                    new_used[str(index)] = used.get(str(index), 0) + 1
                    body |= graph.loop_body(edge)
                    loop_inputs.setdefault(edge.target.node, {})[edge.target.port] = value
                continue
            unhandled = port.type == PortType.FEEDBACK and not any(
                e.source.node == step.node_id and e.source.port == port_name for e in graph.edges
            )
            if unhandled:
                return _Route(failure=StepErrorCode.FEEDBACK_UNHANDLED)
        return _Route(body=frozenset(body), loop_inputs=loop_inputs, used=new_used)

    def _start_loop(self, run_id: str, step: StepRow, route: _Route) -> None:
        if not route.body:
            return
        current = {s.node_id: s for s in repo.current_steps(self.db, run_id)}
        body = [current[node_id] for node_id in sorted(route.body, key=lambda n: current[n].position)]
        created = repo.start_iteration(self.db, run_id, body, route.loop_inputs, route.used)
        for new in created:
            repo.add_event(self.db, run_id, new.id, "step", {"step": step_json(new)})
        self._log(
            run_id,
            step,
            "worker",
            f"되돌림: {len(created)}개 단계를 {created[0].iteration}회차로 다시 합니다",
        )
        self.hub.notify(run_id)

    # 기록 ---------------------------------------------------------------------------
    def _set_step(self, step: StepRow, status: StepStatus, **fields: Any) -> StepRow:
        if status.value != step.status:
            check_transition(StepStatus(step.status), status)
        updated = repo.update_step(self.db, step.id, status=status.value, **fields)
        repo.add_event(self.db, updated.run_id, updated.id, "step", {"step": step_json(updated)})
        self.hub.notify(updated.run_id)
        return updated

    def _publish_run(self, run: RunRow) -> None:
        repo.add_event(self.db, run.id, None, "run", {"run": run_summary_json(run)})
        self.hub.notify(run.id)

    def _log(
        self,
        run_id: str,
        step: StepRow,
        kind: str,
        text: str,
        tool: str | None = None,
        is_error: bool = False,
    ) -> None:
        count = self._log_counts.get(step.id)
        if count is None:
            count = repo.count_step_logs(self.db, step.id)  # 단계마다 한 번(색인 ix_run_events_step_id_kind)
        if count > MAX_LOGS_PER_STEP:
            return
        self._log_counts[step.id] = count + 1
        if count == MAX_LOGS_PER_STEP:
            kind, text, tool, is_error = (
                "worker",
                "로그가 많아 이 단계의 나머지 로그는 남기지 않습니다",
                None,
                False,
            )
        data = {
            "stepId": step.id,
            "nodeId": step.node_id,
            "kind": kind,
            "text": text,
            "tool": tool,
            "isError": is_error,
        }
        repo.add_event(self.db, run_id, step.id, "log", data)
        self.hub.notify(run_id)

    # 작업 폴더 정리 ------------------------------------------------------------------
    async def _cleanup_loop(self) -> None:
        while True:
            try:
                cleanup_work_dirs(
                    self.settings, self.db, utcnow() - timedelta(days=self.settings.retention_days)
                )
            except Exception:
                log.exception("work folder cleanup failed")
            await asyncio.sleep(self.settings.cleanup_interval_seconds)


def scrub_value(value: Any, scrubber: Scrubber) -> Any:
    """출력 JSON 안의 모든 글을 가린다(키는 그대로). 길이는 자르지 않는다."""
    if isinstance(value, str):
        return scrubber.clean(value)
    if isinstance(value, list):
        return [scrub_value(item, scrubber) for item in value]
    if isinstance(value, dict):
        return {key: scrub_value(item, scrubber) for key, item in value.items()}
    return value


def scrub_result(result: NodeResult, scrubber: Scrubber) -> NodeResult:
    if isinstance(result, Succeeded):
        return Succeeded(scrub_value(result.outputs, scrubber), usage=result.usage)
    if isinstance(result, WaitHuman):
        return WaitHuman(scrubber.clean(result.message))
    if isinstance(result, Failed) and result.detail:
        return Failed(result.code, scrubber.head(result.detail, 1000))
    return result


@dataclass(frozen=True)
class _Route:
    """단계 결과의 갈래 처리: 되돌림 구간(없으면 빈 집합) 또는 멈춤 코드."""

    body: frozenset[str] = frozenset()
    loop_inputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    used: dict[str, int] = field(default_factory=dict)
    failure: StepErrorCode | None = None


def _filled(steps: dict[str, StepRow]) -> dict[str, frozenset[str]]:
    """SUCCEEDED 단계가 채운 출력 포트."""
    filled: dict[str, frozenset[str]] = {}
    for node_id, step in steps.items():
        if step.status == StepStatus.SUCCEEDED.value:
            outputs = json.loads(step.outputs_json) if step.outputs_json else {}
            filled[node_id] = frozenset(outputs) if isinstance(outputs, dict) else frozenset()
    return filled


def _usage_of(step: StepRow) -> dict[str, Any] | None:
    """단계 행에 남은 사용량(재시작으로 다시 도는 단계가 이어받는다)."""
    if not step.usage_json:
        return None
    try:
        value = json.loads(step.usage_json)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _usage_field(usage: dict[str, Any] | None) -> dict[str, Any]:
    return {"usage_json": json.dumps(usage)} if usage is not None else {}
