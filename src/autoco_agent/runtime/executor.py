"""실행기(설계 6장): DB에 있는 실행을 asyncio 작업으로 돌린다.

- 단계 = 노드 하나. 입력이 모두 준비된 단계부터, 동시에 `concurrency`개까지.
- 서버 재시작: RUNNING이던 단계는 다시 해도 되는 노드면 PENDING, 아니면 FAILED(INTERRUPTED). WAITING_HUMAN은 그대로.
- 취소: 도는 단계의 asyncio 작업을 취소한다(프로세스 실행기가 자식 프로세스 그룹을 멈춘다) → CANCELLED.
- 서버를 끌 때는 단계를 취소하되 상태를 바꾸지 않는다(다음 시작 때 재시작 규칙).
상태 규칙(전이·도출)은 core.run_state에 있다. 여기는 저장·알림·작업만 한다.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from datetime import timedelta
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine

from autoco_agent.config import Settings
from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.graph import Graph
from autoco_agent.core.registry import Failed, NodeDefinition, NodeRegistry, NodeResult, Succeeded, WaitHuman
from autoco_agent.core.run_state import (
    TERMINAL_RUN,
    RunStatus,
    StepStatus,
    cancel_targets,
    check_transition,
    derive_run_status,
    ready_steps,
    recover_step,
    skip_remaining,
)
from autoco_agent.db import runs as repo
from autoco_agent.db.models import RunRow, StepRow, utcnow
from autoco_agent.runtime.cleanup import cleanup_work_dirs
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.events import EventHub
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
        self._tasks: dict[str, tuple[str, asyncio.Task[None]]] = {}  # step id → (run id, 작업)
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
        for task in (self._loop_task, self._cleanup_task):
            if task is not None:
                task.cancel()
        tasks = [task for _, task in self._tasks.values()]
        for task in tasks:
            task.cancel()
        for task in [*tasks, *(t for t in (self._loop_task, self._cleanup_task) if t)]:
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
            for step in repo.steps_of(self.db, run.id):
                self._recover_step(run, step)
            self._settle(run.id)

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
        steps = {s.node_id: s for s in repo.steps_of(self.db, run.id)}
        statuses = {node_id: StepStatus(s.status) for node_id, s in steps.items()}
        if BLOCKING & set(statuses.values()):
            return
        for node_id in ready_steps(graph, statuses):
            if len(self._tasks) >= self.settings.concurrency:
                return
            self._launch(run, graph, steps[node_id], steps)

    def _launch(self, run: RunRow, graph: Graph, step: StepRow, steps: dict[str, StepRow]) -> None:
        if run.status == RunStatus.QUEUED.value:
            run = repo.update_run(self.db, run.id, status=RunStatus.RUNNING.value, started_at=utcnow())
            self._publish_run(run)
        elif run.status != RunStatus.RUNNING.value:
            run = repo.update_run(self.db, run.id, status=RunStatus.RUNNING.value)
            self._publish_run(run)
        step = self._set_step(step, StepStatus.RUNNING, attempt=step.attempt + 1, started_at=utcnow())
        inputs = self._inputs_for(graph, step.node_id, steps)
        task = asyncio.create_task(self._run_step(run, graph, step, inputs), name=f"step-{step.id}")
        self._tasks[step.id] = (run.id, task)

    def _inputs_for(self, graph: Graph, node_id: str, steps: dict[str, StepRow]) -> dict[str, Any]:
        inputs: dict[str, Any] = {}
        for edge in graph.incoming(node_id):
            source = steps[edge.source.node]
            outputs = json.loads(source.outputs_json) if source.outputs_json else {}
            inputs[edge.target.port] = outputs.get(edge.source.port)
        return inputs

    # 단계 실행 ---------------------------------------------------------------------
    async def _run_step(self, run: RunRow, graph: Graph, step: StepRow, inputs: dict[str, Any]) -> None:
        definition = self.registry.get(step.node_type, step.type_version)
        try:
            result = await self._execute(run, graph, step, inputs, definition)
        except asyncio.CancelledError:
            self._tasks.pop(step.id, None)
            if self._stopping:
                raise
            self._finish_cancelled(run.id, step.id)
            return
        except BaseException:
            self._tasks.pop(step.id, None)
            raise
        self._tasks.pop(step.id, None)
        self._apply_result(run.id, step.id, result)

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
        ctx = self._context(run, step, definition)
        timeout = self.settings.timeout_override_seconds or definition.spec.timeout_seconds
        try:
            return await asyncio.wait_for(definition.execute(ctx, params, inputs), timeout)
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

        ctx = StepContext(
            settings=self.settings,
            run_id=run.id,
            step_id=step.id,
            node_id=step.node_id,
            work_dir=work_dir,
            run_inputs=json.loads(run.inputs_json),
            permissions=definition.spec.permissions,
            _sink=sink,
        )
        ctx.processes.grace = self.settings.kill_grace_seconds
        return ctx

    def _apply_result(self, run_id: str, step_id: str, result: NodeResult) -> None:
        step = repo.get_step(self.db, step_id)
        if step is None or step.status != StepStatus.RUNNING.value:
            return
        if isinstance(result, Succeeded):
            usage = json.dumps(result.usage) if result.usage else None
            self._set_step(
                step,
                StepStatus.SUCCEEDED,
                outputs_json=json.dumps(result.outputs, ensure_ascii=False),
                usage_json=usage,
                finished_at=utcnow(),
            )
        elif isinstance(result, WaitHuman):
            self._set_step(step, StepStatus.WAITING_HUMAN, wait_message=result.message)
        else:
            self._set_step(
                step,
                StepStatus.FAILED,
                error_code=result.code.value,
                error_detail=result.detail,
                finished_at=utcnow(),
            )
        self._settle(run_id)
        self.wake()

    def _finish_cancelled(self, run_id: str, step_id: str) -> None:
        step = repo.get_step(self.db, step_id)
        if step is not None and step.status == StepStatus.RUNNING.value:
            self._set_step(
                step, StepStatus.CANCELLED, error_code=StepErrorCode.CANCELLED.value, finished_at=utcnow()
            )
        self._settle(run_id)
        self.wake()

    # 실행 상태 정리 ------------------------------------------------------------------
    def _settle(self, run_id: str) -> None:
        run = repo.get_run(self.db, run_id)
        if run is None or run.status in {s.value for s in TERMINAL_RUN}:
            return
        steps = repo.steps_of(self.db, run_id)
        statuses = {s.node_id: StepStatus(s.status) for s in steps}
        if any(rid == run_id for rid, _ in self._tasks.values()):
            return
        graph = Graph.model_validate(json.loads(run.graph_json))
        blocked = bool(BLOCKING & set(statuses.values()))
        if not blocked and not run.cancel_requested and ready_steps(graph, statuses):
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
        steps = repo.steps_of(self.db, run_id)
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
        if approved:
            fields["outputs_json"] = json.dumps(definition.decide(True, note), ensure_ascii=False)
        target = StepStatus.SUCCEEDED if approved else StepStatus.REJECTED
        updated = self._set_step(step, target, **fields)
        self._settle(run_id)
        self.wake()
        return updated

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
        count = repo.count_step_logs(self.db, step.id)
        if count > MAX_LOGS_PER_STEP:
            return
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
