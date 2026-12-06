from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine

from autoco_agent.config import Settings
from autoco_agent.core.graph import Graph
from autoco_agent.db import runs as repo
from autoco_agent.db.engine import create_db_engine, migrate
from autoco_agent.db.models import RunRow, utcnow
from autoco_agent.runtime.cleanup import cleanup_work_dirs
from autoco_agent.runtime.datadir import ensure_data_dir
from autoco_agent.runtime.events import EventHub
from autoco_agent.runtime.executor import Executor, RunFinished, StepNotWaiting
from tests.fakes.nodes import CALLS, chain, edge, fake_registry, node

INPUTS = {"repo": "octo/hello", "issue": 1}


@pytest.fixture
def db(settings: Settings) -> Engine:
    ensure_data_dir(settings)
    engine = create_db_engine(settings.db_path)
    migrate(engine)
    return engine


@pytest.fixture
async def executor(settings: Settings, db: Engine) -> AsyncIterator[Executor]:
    CALLS.clear()
    ex = Executor(settings, db, fake_registry(), EventHub())
    await ex.start()
    yield ex
    await ex.stop()


def start(ex: Executor, raw: dict[str, Any]) -> RunRow:
    run, _ = repo.create_run(ex.db, "f" * 32, "flow", 1, Graph.model_validate(raw), INPUTS)
    ex.wake()
    return run


def statuses(ex: Executor, run_id: str) -> dict[str, str]:
    return {s.node_id: s.status for s in repo.steps_of(ex.db, run_id)}


async def wait_run(ex: Executor, run_id: str, *wanted: str, timeout: float = 5.0) -> RunRow:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        run = repo.get_run(ex.db, run_id)
        assert run is not None
        if run.status in wanted:
            return run
        await asyncio.sleep(0.02)
    raise AssertionError(f"run did not reach {wanted}, steps {statuses(ex, run_id)}")


def step_of(ex: Executor, run_id: str, node_id: str) -> Any:
    return next(s for s in repo.steps_of(ex.db, run_id) if s.node_id == node_id)


async def test_chain_runs_in_order_and_passes_outputs(executor: Executor) -> None:
    raw = chain("t.work", "t.work")
    raw["nodes"][1]["params"] = {"label": "a"}
    raw["nodes"][2]["params"] = {"label": "b"}
    run = start(executor, raw)
    finished = await wait_run(executor, run.id, "SUCCEEDED")
    assert finished.started_at and finished.finished_at
    assert CALLS == ["trigger", "work:a", "work:b"]
    last = json.loads(step_of(executor, run.id, "n2").outputs_json)
    assert last["out"]["from"] == {"label": "a", "from": {"repo": "octo/hello", "number": 1}}
    kinds = [e.kind for e in repo.events_after(executor.db, run.id, 0)]
    assert "log" in kinds and kinds[-1] == "run"


async def test_failure_skips_rest(executor: Executor) -> None:
    raw = chain("t.work", "t.work")
    raw["nodes"][1]["params"] = {"mode": "fail"}
    run = start(executor, raw)
    await wait_run(executor, run.id, "FAILED")
    assert statuses(executor, run.id) == {"n0": "SUCCEEDED", "n1": "FAILED", "n2": "SKIPPED"}
    failed = step_of(executor, run.id, "n1")
    assert failed.error_code == "NODE_FAILED"
    assert failed.error_detail == "fake failure"


async def test_crash_is_internal_error(executor: Executor) -> None:
    raw = chain("t.work")
    raw["nodes"][1]["params"] = {"mode": "crash"}
    run = start(executor, raw)
    await wait_run(executor, run.id, "FAILED")
    assert step_of(executor, run.id, "n1").error_code == "INTERNAL"


async def test_timeout(settings: Settings, db: Engine) -> None:
    ex = Executor(replace(settings, timeout_override_seconds=0.2), db, fake_registry(), EventHub())
    await ex.start()
    try:
        raw = chain("t.work")
        raw["nodes"][1]["params"] = {"mode": "sleep", "seconds": 5}
        run = start(ex, raw)
        await wait_run(ex, run.id, "FAILED")
        assert step_of(ex, run.id, "n1").error_code == "TIMEOUT"
    finally:
        await ex.stop()


async def test_human_wait_then_approve(executor: Executor) -> None:
    raw = chain("t.human")
    raw["nodes"].append(node("after", "t.repo"))
    raw["edges"].append(edge("n0", "out", "after", "in"))
    raw["edges"][0]["to"]["node"] = "n1"
    run = start(executor, raw)
    await wait_run(executor, run.id, "WAITING_HUMAN")
    human = step_of(executor, run.id, "n1")
    assert human.status == "WAITING_HUMAN"
    assert human.wait_message == "please decide"
    with pytest.raises(StepNotWaiting):
        executor.decide(run.id, step_of(executor, run.id, "n0").id, True, "")
    decided = executor.decide(run.id, human.id, True, "looks good")
    assert decided.status == "SUCCEEDED"
    assert json.loads(decided.outputs_json or "{}") == {"out": {"approved": True, "note": "looks good"}}
    await wait_run(executor, run.id, "SUCCEEDED")


async def test_human_reject_ends_run(executor: Executor) -> None:
    raw = chain("t.human")
    run = start(executor, raw)
    await wait_run(executor, run.id, "WAITING_HUMAN")
    human = step_of(executor, run.id, "n1")
    rejected = executor.decide(run.id, human.id, False, "no")
    assert (rejected.status, rejected.decision, rejected.decision_note) == ("REJECTED", "rejected", "no")
    await wait_run(executor, run.id, "REJECTED")
    with pytest.raises(StepNotWaiting):
        executor.decide(run.id, human.id, True, "")


async def test_cancel_running_step(executor: Executor) -> None:
    raw = chain("t.work", "t.work")
    raw["nodes"][1]["params"] = {"mode": "sleep", "seconds": 30}
    run = start(executor, raw)
    await _wait_step(executor, run.id, "n1", "RUNNING")
    executor.cancel(run.id)
    await wait_run(executor, run.id, "CANCELLED")
    assert statuses(executor, run.id) == {"n0": "SUCCEEDED", "n1": "CANCELLED", "n2": "SKIPPED"}
    with pytest.raises(RunFinished):
        executor.cancel(run.id)


async def test_cancel_waiting_human(executor: Executor) -> None:
    run = start(executor, chain("t.human"))
    await wait_run(executor, run.id, "WAITING_HUMAN")
    executor.cancel(run.id)
    await wait_run(executor, run.id, "CANCELLED")
    assert statuses(executor, run.id)["n1"] == "CANCELLED"


async def test_cancel_kills_process_tree(executor: Executor, settings: Settings) -> None:
    run = start(executor, chain("t.proc"))
    work = settings.runs_dir / run.id
    await _wait_file(work / "child.pid")
    child = int((work / "child.pid").read_text())
    parent = int((work / "parent.pid").read_text())
    assert _alive(child) and _alive(parent)
    executor.cancel(run.id)
    await wait_run(executor, run.id, "CANCELLED")
    await _wait_dead(child)
    await _wait_dead(parent)


async def test_restart_recovery(settings: Settings, db: Engine) -> None:
    graph_safe = Graph.model_validate(chain("t.work"))
    graph_once = Graph.model_validate(chain("t.once"))
    graph_human = Graph.model_validate(chain("t.human"))
    safe, _ = repo.create_run(db, "f" * 32, "f", 1, graph_safe, INPUTS)
    once, _ = repo.create_run(db, "f" * 32, "f", 1, graph_once, INPUTS)
    human, _ = repo.create_run(db, "f" * 32, "f", 1, graph_human, INPUTS)
    for run in (safe, once, human):
        repo.update_run(db, run.id, status="RUNNING")
        steps = repo.steps_of(db, run.id)
        repo.update_step(db, steps[0].id, status="SUCCEEDED", outputs_json=json.dumps({"out": {}}))
    repo.update_step(db, repo.steps_of(db, safe.id)[1].id, status="RUNNING", attempt=1)
    repo.update_step(db, repo.steps_of(db, once.id)[1].id, status="RUNNING", attempt=1)
    repo.update_step(db, repo.steps_of(db, human.id)[1].id, status="WAITING_HUMAN")
    repo.update_run(db, human.id, status="WAITING_HUMAN")

    ex = Executor(settings, db, fake_registry(), EventHub())
    await ex.start()
    try:
        await wait_run(ex, safe.id, "SUCCEEDED")
        assert step_of(ex, safe.id, "n1").attempt == 2
        await wait_run(ex, once.id, "FAILED")
        assert step_of(ex, once.id, "n1").error_code == "INTERRUPTED"
        assert repo.get_run(db, human.id).status == "WAITING_HUMAN"  # type: ignore[union-attr]
        assert step_of(ex, human.id, "n1").status == "WAITING_HUMAN"
    finally:
        await ex.stop()


async def test_stop_leaves_running_step_for_recovery(settings: Settings, db: Engine) -> None:
    ex = Executor(settings, db, fake_registry(), EventHub())
    await ex.start()
    raw = chain("t.work")
    raw["nodes"][1]["params"] = {"mode": "sleep", "seconds": 30}
    run = start(ex, raw)
    await _wait_step(ex, run.id, "n1", "RUNNING")
    await ex.stop()
    assert step_of(ex, run.id, "n1").status == "RUNNING"
    assert repo.get_run(db, run.id).status == "RUNNING"  # type: ignore[union-attr]


async def test_concurrency_limit(executor: Executor) -> None:
    raw = chain("t.work")
    raw["nodes"][1]["params"] = {"mode": "sleep", "seconds": 0.3}
    first = start(executor, raw)
    second = start(executor, raw)
    seen_parallel = False
    for _ in range(60):
        running = [
            s for r in (first, second) for s in repo.steps_of(executor.db, r.id) if s.status == "RUNNING"
        ]
        seen_parallel = seen_parallel or len(running) > 1
        await asyncio.sleep(0.02)
    await wait_run(executor, first.id, "SUCCEEDED")
    await wait_run(executor, second.id, "SUCCEEDED")
    assert not seen_parallel


async def test_cleanup_removes_old_work_dirs(executor: Executor, settings: Settings) -> None:
    run = start(executor, chain("t.work"))
    await wait_run(executor, run.id, "SUCCEEDED")
    work = settings.runs_dir / run.id
    assert work.is_dir()
    assert cleanup_work_dirs(settings, executor.db, utcnow() - timedelta(days=7)) == 0
    assert cleanup_work_dirs(settings, executor.db, utcnow() + timedelta(seconds=1)) == 1
    assert not work.exists()
    assert repo.get_run(executor.db, run.id).work_dir_removed  # type: ignore[union-attr]


async def _wait_step(ex: Executor, run_id: str, node_id: str, status: str) -> None:
    for _ in range(250):
        if statuses(ex, run_id).get(node_id) == status:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(statuses(ex, run_id))


async def _wait_file(path: Path) -> None:
    for _ in range(250):
        if path.exists() and path.read_text().strip():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"{path} missing")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def _wait_dead(pid: int) -> None:
    for _ in range(250):
        if not _alive(pid):
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"pid {pid} still alive")


async def test_cancel_before_first_await_does_not_leak_step(executor: Executor) -> None:
    raw = chain("t.work")
    run, _ = repo.create_run(executor.db, "f" * 32, "flow", 1, Graph.model_validate(raw), INPUTS)
    # 예약과 취소를 await 없이 이어서 한다: 단계 작업은 만들어졌지만 한 줄도 돌지 않았다
    executor._schedule()
    assert executor._tasks
    executor.cancel(run.id)
    await wait_run(executor, run.id, "CANCELLED")
    await executor.idle()
    assert statuses(executor, run.id) == {"n0": "CANCELLED", "n1": "SKIPPED"}
    assert executor._tasks == {}
    assert CALLS == []


async def test_error_while_saving_result_fails_step_as_internal(executor: Executor) -> None:
    raw = chain("t.work", "t.work")
    raw["nodes"][1]["params"] = {"mode": "badout"}
    run = start(executor, raw)
    await wait_run(executor, run.id, "FAILED")
    failed = step_of(executor, run.id, "n1")
    assert (failed.status, failed.error_code, failed.error_detail) == ("FAILED", "INTERNAL", None)
    assert statuses(executor, run.id)["n2"] == "SKIPPED"
    await executor.idle()
    assert executor._tasks == {}


async def test_outputs_are_scrubbed_before_storing(executor: Executor) -> None:
    raw = chain("t.work")
    raw["nodes"][1]["params"] = {"mode": "secret"}
    run = start(executor, raw)
    await wait_run(executor, run.id, "SUCCEEDED")
    stored = step_of(executor, run.id, "n1").outputs_json
    assert "AKIAIOSFODNN7EXAMPLE" not in stored and "xoxb-" not in stored
    assert json.loads(stored)["out"]["note"] == "key [가림]"
    for row in repo.events_after(executor.db, run.id, 0, limit=10_000):
        assert "AKIAIOSFODNN7EXAMPLE" not in row.data_json


async def test_log_count_is_read_once_per_step(executor: Executor, monkeypatch: pytest.MonkeyPatch) -> None:
    from autoco_agent.runtime import executor as executor_module

    calls: list[str] = []
    original = repo.count_step_logs

    def counting(db: Engine, step_id: str) -> int:
        calls.append(step_id)
        return original(db, step_id)

    monkeypatch.setattr(repo, "count_step_logs", counting)
    monkeypatch.setattr(executor_module, "MAX_LOGS_PER_STEP", 10)
    raw = chain("t.work")
    raw["nodes"][1]["params"] = {"mode": "chatty"}
    run = start(executor, raw)
    await wait_run(executor, run.id, "SUCCEEDED")
    chatty = step_of(executor, run.id, "n1")
    assert calls == [chatty.id]  # 로그 51줄에 COUNT 한 번
    logs = [
        json.loads(e.data_json)["text"]
        for e in repo.events_after(executor.db, run.id, 0, limit=10_000)
        if e.kind == "log" and e.step_id == chatty.id
    ]
    assert len(logs) == 11
    assert logs[-1] == "로그가 많아 이 단계의 나머지 로그는 남기지 않습니다"


async def test_step_records_child_process_groups(executor: Executor, settings: Settings) -> None:
    run = start(executor, chain("t.proc"))
    work = settings.runs_dir / run.id
    await _wait_file(work / "parent.pid")
    parent = int((work / "parent.pid").read_text())
    records = json.loads(step_of(executor, run.id, "n1").processes_json or "[]")
    assert [r["pgid"] for r in records] == [parent]
    assert records[0]["exe"] == "/bin/sh"
    executor.cancel(run.id)
    await wait_run(executor, run.id, "CANCELLED")
    await executor.idle()
    assert step_of(executor, run.id, "n1").processes_json is None


def _orphan(command: list[str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(command, start_new_session=True)


async def test_recovery_kills_orphaned_process_group(settings: Settings, db: Engine) -> None:
    graph = Graph.model_validate(chain("t.work"))
    ours = _orphan(["/bin/sleep", "600"])
    foreign = _orphan(["/bin/sleep", "601"])
    try:
        runs = []
        for proc, exe in ((ours, "/bin/sleep"), (foreign, "/usr/bin/git")):
            run, steps = repo.create_run(db, "f" * 32, "f", 1, graph, INPUTS)
            repo.update_run(db, run.id, status="RUNNING")
            repo.update_step(db, steps[0].id, status="SUCCEEDED", outputs_json=json.dumps({"out": {}}))
            record = {"pgid": proc.pid, "exe": exe, "startedAt": time.time()}
            repo.update_step(
                db, steps[1].id, status="RUNNING", attempt=1, processes_json=json.dumps([record])
            )
            runs.append(run)
        ex = Executor(replace(settings, kill_grace_seconds=1.0), db, fake_registry(), EventHub())
        await ex.start()
        try:
            await wait_run(ex, runs[0].id, "SUCCEEDED")
            await wait_run(ex, runs[1].id, "SUCCEEDED")
        finally:
            await ex.stop()
        assert ours.wait(timeout=5) is not None  # 기록과 맞는 그룹은 멈췄다
        assert foreign.poll() is None  # 실행 파일이 다른(우리 것이 아닌) 그룹은 건드리지 않았다
        texts = [
            json.loads(e.data_json).get("text")
            for e in repo.events_after(db, runs[0].id, 0, limit=1000)
            if e.kind == "log"
        ]
        assert "서버가 갑자기 멈춰 남은 자식 프로세스 그룹 1개를 멈췄습니다" in texts
        assert step_of(ex, runs[0].id, "n1").processes_json is None
    finally:
        for proc in (ours, foreign):
            if proc.poll() is None:
                proc.kill()
                proc.wait()


async def test_recovery_ignores_reused_pid(settings: Settings) -> None:
    from autoco_agent.runtime.process import owned_orphan

    proc = _orphan(["/bin/sleep", "600"])
    try:
        record = {"pgid": proc.pid, "exe": "/bin/sleep", "startedAt": time.time() - 3600}
        assert owned_orphan(record) is False  # 시작 시각이 기록과 다르다(pid 재사용)
        assert owned_orphan({**record, "startedAt": time.time()}) is True
        assert owned_orphan({"pgid": os.getpgrp(), "exe": "/bin/sleep", "startedAt": time.time()}) is False
        assert owned_orphan({"pgid": "x"}) is False
    finally:
        proc.kill()
        proc.wait()
