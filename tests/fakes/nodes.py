"""엔진·검증 테스트용 가짜 노드. 동작은 속성으로 고른다."""

from __future__ import annotations

import asyncio
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import (
    Failed,
    NodeDefinition,
    NodeRegistry,
    NodeResult,
    NodeSpec,
    Succeeded,
    WaitHuman,
)
from autoco_agent.runtime.process import child_env, run_process


class NoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TriggerInputs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    issue: int = Field(ge=1)


class WorkParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(default="", max_length=20)
    mode: str = Field(default="ok", pattern=r"^(ok|fail|sleep|crash|badout|secret|chatty)$")
    seconds: float = Field(default=0.0, ge=0, le=60)


# 테스트가 실행 기록을 본다
CALLS: list[str] = []


async def _trigger(ctx: Any, params: NoParams, inputs: dict[str, Any]) -> NodeResult:
    CALLS.append("trigger")
    return Succeeded({"out": {"repo": ctx.run_inputs["repo"], "number": ctx.run_inputs["issue"]}})


async def _work(ctx: Any, params: WorkParams, inputs: dict[str, Any]) -> NodeResult:
    CALLS.append(f"work:{params.label}")
    ctx.log("worker", f"work {params.label}")
    if params.mode == "fail":
        return Failed(StepErrorCode.NODE_FAILED, "fake failure")
    if params.mode == "crash":
        raise RuntimeError("boom")
    if params.mode == "sleep":
        await asyncio.sleep(params.seconds)
    if params.mode == "badout":
        return Succeeded({"out": {"value": object()}})  # JSON으로 저장할 수 없는 출력
    if params.mode == "secret":
        return Succeeded(
            {"out": {"note": "key AKIAIOSFODNN7EXAMPLE", "list": ["xoxb-1234567890-abcdefghijkl"]}}
        )
    if params.mode == "chatty":
        for index in range(50):
            ctx.log("worker", f"line {index}")
    return Succeeded({"out": {"label": params.label, "from": inputs.get("in")}})


async def _proc(ctx: Any, params: NoParams, inputs: dict[str, Any]) -> NodeResult:
    """자식과 손자 프로세스를 띄우고 기다린다(취소 때 프로세스 트리가 멈추는지 보는 용도)."""
    script = 'sleep 600 & echo $! > "$1/child.pid"; echo $$ > "$1/parent.pid"; wait'
    await run_process(
        ["/bin/sh", "-c", script, "sh", str(ctx.work_dir)],
        cwd=ctx.work_dir,
        env=child_env(ctx.settings.child_path),
        group=ctx.processes,
        kill_grace=1.0,
    )
    return Succeeded({"out": {}})


async def _human(ctx: Any, params: NoParams, inputs: dict[str, Any]) -> NodeResult:
    CALLS.append("human")
    return WaitHuman("please decide")


def _decide(approved: bool, note: str) -> dict[str, Any]:
    return {"out": {"approved": approved, "note": note}}


def _spec(type_: str, **kw: Any) -> NodeSpec:
    base: dict[str, Any] = {
        "type": type_,
        "type_version": 1,
        "title": type_,
        "description": "fake",
        "category": "test",
        "inputs": (),
        "outputs": (),
        "params_model": NoParams,
        "permissions": frozenset({Permission.READ_REPO}),
        "timeout_seconds": 30,
        "retry_safe": True,
    }
    base.update(kw)
    return NodeSpec(**base)


def fake_registry() -> NodeRegistry:
    registry = NodeRegistry()
    registry.register(
        NodeDefinition(
            _spec(
                "t.trigger",
                outputs=(Port("out", PortType.ISSUE, "out"),),
                trigger=True,
                run_inputs_model=TriggerInputs,
            ),
            _trigger,
        )
    )
    registry.register(
        NodeDefinition(
            _spec(
                "t.work",
                inputs=(Port("in", PortType.ISSUE, "in"),),
                outputs=(Port("out", PortType.ISSUE, "out"),),
                params_model=WorkParams,
            ),
            _work,
        )
    )
    registry.register(
        NodeDefinition(
            _spec(
                "t.once",
                inputs=(Port("in", PortType.ISSUE, "in"),),
                outputs=(Port("out", PortType.ISSUE, "out"),),
                params_model=WorkParams,
                retry_safe=False,
            ),
            _work,
        )
    )
    registry.register(
        NodeDefinition(
            _spec(
                "t.repo",
                inputs=(Port("in", PortType.ISSUE, "in"), Port("opt", PortType.SPEC, "opt", required=False)),
                outputs=(Port("out", PortType.REPO, "out"),),
            ),
            _work_no_params,
        )
    )
    registry.register(
        NodeDefinition(
            _spec(
                "t.human",
                inputs=(Port("in", PortType.ISSUE, "in"),),
                outputs=(Port("out", PortType.APPROVAL, "out"),),
                human=True,
            ),
            _human,
            decide=_decide,
        )
    )
    registry.register(
        NodeDefinition(
            _spec(
                "t.approved",
                inputs=(Port("in", PortType.APPROVAL, "in"),),
                outputs=(Port("out", PortType.ISSUE, "out"),),
                params_model=WorkParams,
            ),
            _work,
        )
    )
    registry.register(
        NodeDefinition(
            _spec(
                "t.proc",
                inputs=(Port("in", PortType.ISSUE, "in"),),
                outputs=(Port("out", PortType.ISSUE, "out"),),
            ),
            _proc,
        )
    )
    return registry


async def _work_no_params(ctx: Any, params: NoParams, inputs: dict[str, Any]) -> NodeResult:
    return Succeeded({"out": {"repo": "x"}})


def node(node_id: str, type_: str, **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": type_, "typeVersion": 1, "params": params, "position": {"x": 0, "y": 0}}


def edge(src: str, src_port: str, dst: str, dst_port: str) -> dict[str, Any]:
    return {"from": {"node": src, "port": src_port}, "to": {"node": dst, "port": dst_port}}


def chain(*types: str) -> dict[str, Any]:
    """t.trigger → 차례로 이어진 그래프(각 노드 id는 n0, n1, …)."""
    nodes = [node("n0", "t.trigger")]
    edges = []
    for index, type_ in enumerate(types, start=1):
        nodes.append(node(f"n{index}", type_))
        edges.append(edge(f"n{index - 1}", "out", f"n{index}", "in"))
    return {"nodes": nodes, "edges": edges}
