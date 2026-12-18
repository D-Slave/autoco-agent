"""단계 블록(설계 `docs/specs/2026-12-18-stage-blocks.md`): 단계 설정 → 노드 그래프, 그래프 → 단계 설정 짐작.

- `compile_stages`: 같은 설정이면 늘 같은 그래프(노드 id·위치 고정). 실행은 지금처럼 그래프로 돈다.
- `infer_stages`: 단계 설정이 없는 흐름(예제·옛 흐름)을 블록으로 열 수 있는지. 그래프에서 설정을 읽고, 그 설정으로 만든 그래프가
  원래와 **같은 모양**(노드 종류·버전·속성·연결, 노드 id와 위치는 무시)일 때만 설정을 돌려준다.
- 속성 값의 범위(문자 길이·턴 수 등)는 여기서 다시 보지 않는다: 만든 그래프가 저장 검사(`validate_graph`)를 그대로 거친다.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from autoco_agent.core.graph import Graph
from autoco_agent.core.registry import NodeRegistry

SKILL_ID = r"^[0-9a-f]{32}$"
MAX_SKILLS = 8
LOOP_MAX = 5
COLUMN = 260
RUNNER_ROW = 240
SKILL_ROW = 420

Runner = Literal["claude", "codex"]
Loops = int
SkillIds = list[str]


class _Stage(BaseModel):
    model_config = ConfigDict(extra="ignore")


class TriggerStage(_Stage):
    kind: Literal["manual", "label"] = "manual"
    # 수동 시작: 실행 창의 레포 기본값
    defaultRepo: str = Field(default="", max_length=200)
    # 라벨 트리거
    repo: str = Field(default="", max_length=200)
    label: str = Field(default="autoco", max_length=100)
    pollMinutes: int = 5


class _AiStage(_Stage):
    runner: Runner = "claude"
    model: str = Field(default="", max_length=100)
    skills: list[str] = Field(default_factory=list, max_length=MAX_SKILLS)
    extraInstructions: str = Field(default="", max_length=8000)

    @model_validator(mode="after")
    def _skills(self) -> _AiStage:
        if any(not re.match(SKILL_ID, s) for s in self.skills):
            raise ValueError("skill id")
        if len(set(self.skills)) != len(self.skills):
            raise ValueError("duplicate skill")
        return self


class DesignStage(_AiStage):
    language: Literal["auto", "ko", "en"] = "auto"
    approval: bool = True
    maxLoops: Loops = Field(default=2, ge=0, le=LOOP_MAX)


class ImplementStage(_AiStage):
    enabled: bool = True
    maxTurns: int = 80
    review: bool = True
    reviewBlockOn: Literal["blocker", "major"] = "blocker"
    maxLoops: Loops = Field(default=2, ge=0, le=LOOP_MAX)


class TestStage(_Stage):
    __test__ = False  # pytest가 시험 묶음으로 읽지 않게

    enabled: bool = True
    maxLoops: Loops = Field(default=2, ge=0, le=LOOP_MAX)


class PrStage(_Stage):
    enabled: bool = True
    draft: bool = False
    # None이면 노드 기본값(설계 문서 PR은 docs/agent/issue-{number}.md, 코드 PR은 문서 없음)
    docPath: str | None = Field(default=None, max_length=200)
    branchPrefix: str | None = Field(default=None, max_length=100)
    waitCi: bool = False
    ciPollSeconds: int = 60
    ciTimeoutMinutes: int = 60
    prFeedback: bool = False
    feedbackPollMinutes: int = 5
    feedbackTimeoutHours: int = 24
    maxLoops: Loops = Field(default=2, ge=0, le=LOOP_MAX)


class MergeStage(_Stage):
    enabled: bool = False
    method: Literal["merge", "squash", "rebase"] = "merge"


class Stages(_Stage):
    version: Literal[1] = 1
    trigger: TriggerStage = Field(default_factory=TriggerStage)
    design: DesignStage = Field(default_factory=DesignStage)
    implement: ImplementStage = Field(default_factory=ImplementStage)
    test: TestStage = Field(default_factory=TestStage)
    pr: PrStage = Field(default_factory=PrStage)
    merge: MergeStage = Field(default_factory=MergeStage)

    @model_validator(mode="after")
    def _combination(self) -> Stages:
        # 되돌아갈 곳(구현)이 있어야 하는 작업, PR이 있어야 하는 병합(설계 1장)
        if not self.implement.enabled and (self.test.enabled or self.pr.waitCi or self.pr.prFeedback):
            raise ValueError("test, CI wait and PR feedback need the implement stage")
        if self.merge.enabled and not self.pr.enabled:
            raise ValueError("merge needs the PR stage")
        if self.pr.enabled and not self.implement.enabled and not self.design.approval:
            # 설계 문서 PR(github.pr v2)은 사람 승인을 입력으로 받는다
            raise ValueError("a design document PR needs design approval")
        return self

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


# ── 단계 설정 → 그래프 ─────────────────────────────────────────────


class _Builder:
    def __init__(self) -> None:
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []

    def node(
        self, node_id: str, node_type: str, version: int, params: dict[str, Any], x: float, y: float = 0
    ) -> str:
        self.nodes.append(
            {
                "id": node_id,
                "type": node_type,
                "typeVersion": version,
                "params": params,
                "position": {"x": x, "y": y},
            }
        )
        return node_id

    def edge(self, src: str, src_port: str, dst: str, dst_port: str, loop: int | None = None) -> None:
        edge: dict[str, Any] = {
            "from": {"node": src, "port": src_port},
            "to": {"node": dst, "port": dst_port},
        }
        if loop is not None:
            edge["loop"] = {"maxIterations": loop}
        self.edges.append(edge)

    def loop(self, src: str, src_port: str, dst: str, dst_port: str, max_loops: int) -> None:
        if max_loops > 0:
            self.edge(src, src_port, dst, dst_port, loop=max_loops)

    def chain(self, prefix: str, start: tuple[str, str], skills: list[str], x: float) -> tuple[str, str]:
        """실행기 줄에 스킬 노드를 차례로 끼우고 줄 끝을 돌려준다."""
        end = start
        for i, skill_id in enumerate(skills, start=1):
            node_id = self.node(
                f"{prefix}-skill-{i}",
                "skill.attach",
                1,
                {"skills": [skill_id]},
                x + COLUMN * (i - 1),
                SKILL_ROW,
            )
            self.edge(end[0], end[1], node_id, "runner")
            end = (node_id, "runner")
        return end


Port = tuple[str, str]


def _compile_head(b: _Builder, stages: Stages, col: Any) -> tuple[str | None, str, float]:
    """시작·레포 가져오기·실행기·설계(·설계 승인). (설계 승인 노드, 설계 실행기 노드, 실행기 열)."""
    t = stages.trigger
    if t.kind == "manual":
        b.node("trigger", "trigger.manual", 1, {"defaultRepo": t.defaultRepo}, next(col))
    else:
        label = {"repo": t.repo, "label": t.label, "pollMinutes": t.pollMinutes}
        b.node("trigger", "trigger.issue_label", 1, label, next(col))
    clone_x = next(col)
    b.node("clone", "github.clone", 1, {}, clone_x)
    b.edge("trigger", "issue", "clone", "issue")

    d = stages.design
    runner = "runner" if _shared_runner(stages) else "design-runner"
    b.node(runner, "runner.select", 1, {"runner": d.runner, "model": d.model}, clone_x, RUNNER_ROW)
    design_x = next(col)
    b.node(
        "design", "ai.design", 5, {"language": d.language, "extraInstructions": d.extraInstructions}, design_x
    )
    b.edge("trigger", "issue", "design", "issue")
    b.edge("clone", "repo", "design", "repo")
    end = b.chain("design", (runner, "runner"), d.skills, design_x)
    b.edge(end[0], end[1], "design", "runner")
    approval: str | None = None
    if d.approval:
        approval = b.node("design-approve", "human.approval", 2, {}, next(col))
        b.edge("design", "spec", approval, "spec")
        b.loop(approval, "rejected", "design", "feedback", d.maxLoops)
    return approval, runner, clone_x


def _shared_runner(stages: Stages) -> bool:
    """설계·구현이 같은 실행기·모델이면 실행기 노드 하나를 같이 쓴다(예제 v2처럼)."""
    d, im = stages.design, stages.implement
    return im.enabled and (d.runner, d.model) == (im.runner, im.model)


def _compile_implement(b: _Builder, stages: Stages, col: Any, approval: str | None, runner: str) -> Port:
    """구현(·리뷰·테스트). 마지막 변경 출력."""
    im = stages.implement
    impl_x = next(col)
    if not _shared_runner(stages):
        runner = b.node(
            "impl-runner", "runner.select", 1, {"runner": im.runner, "model": im.model}, impl_x, RUNNER_ROW
        )
    b.node(
        "implement",
        "ai.implement",
        3,
        {"extraInstructions": im.extraInstructions, "maxTurns": im.maxTurns},
        impl_x,
    )
    b.edge("clone", "repo", "implement", "repo")
    b.edge("design", "spec", "implement", "spec")
    if approval:
        b.edge(approval, "approved", "implement", "approval")
    end = b.chain("impl", (runner, "runner"), im.skills, impl_x)
    b.edge(end[0], end[1], "implement", "runner")
    change: Port = ("implement", "change")
    if im.review:
        b.node("review", "ai.review", 3, {"blockOn": im.reviewBlockOn}, next(col))
        b.edge("implement", "change", "review", "change")
        b.edge("design", "spec", "review", "spec")
        b.edge(end[0], end[1], "review", "runner")
        b.loop("review", "changes", "implement", "feedback", im.maxLoops)
        change = ("review", "approved")
    if stages.test.enabled:
        b.node("check", "check.run", 1, {}, next(col))
        b.edge(change[0], change[1], "check", "change")
        b.loop("check", "failed", "implement", "feedback", stages.test.maxLoops)
        change = ("check", "passed")
    return change


def _compile_pr(b: _Builder, stages: Stages, col: Any, approval: str | None, change: Port | None) -> Port:
    """PR(코드 PR 또는 설계 문서 PR). 마지막 PR 출력."""
    p = stages.pr
    params: dict[str, Any] = {"draft": p.draft}
    if p.docPath is not None:
        params["docPath"] = p.docPath
    if change is not None:
        b.node("pr", "github.pr", 3, params, next(col))
        b.edge(change[0], change[1], "pr", "change")
    else:
        if p.branchPrefix is not None:
            params["branchPrefix"] = p.branchPrefix
        b.node("pr", "github.pr", 2, params, next(col))
        b.edge("clone", "repo", "pr", "repo")
    b.edge("design", "spec", "pr", "spec")
    if approval:
        b.edge(approval, "approved", "pr", "approval")
    last: Port = ("pr", "pr")
    if p.waitCi:
        b.node(
            "ci",
            "github.wait_ci",
            1,
            {"pollSeconds": p.ciPollSeconds, "timeoutMinutes": p.ciTimeoutMinutes},
            next(col),
        )
        b.edge(last[0], last[1], "ci", "pr")
        b.loop("ci", "failed", "implement", "feedback", p.maxLoops)
        last = ("ci", "passed")
    if p.prFeedback:
        feedback = {"pollMinutes": p.feedbackPollMinutes, "timeoutHours": p.feedbackTimeoutHours}
        b.node("pr-feedback", "github.pr_feedback", 1, feedback, next(col))
        b.edge(last[0], last[1], "pr-feedback", "pr")
        b.loop("pr-feedback", "feedback", "implement", "feedback", p.maxLoops)
        last = ("pr-feedback", "pr")
    return last


def compile_stages(stages: Stages) -> Graph:
    b = _Builder()
    col = iter(range(0, 10_000, COLUMN))
    approval, runner, _ = _compile_head(b, stages, col)
    change = _compile_implement(b, stages, col, approval, runner) if stages.implement.enabled else None
    if stages.pr.enabled:
        last = _compile_pr(b, stages, col, approval, change)
        if stages.merge.enabled:
            b.node("merge-approve", "human.approval", 2, {}, next(col))
            b.node("merge", "github.merge", 1, {"method": stages.merge.method}, next(col))
            b.edge(last[0], last[1], "merge-approve", "pr")
            b.edge(last[0], last[1], "merge", "pr")
            b.edge("merge-approve", "approved", "merge", "approval")
    return Graph.model_validate({"nodes": b.nodes, "edges": b.edges})


# ── 그래프 → 단계 설정 ─────────────────────────────────────────────


class _NotStages(Exception):
    pass


# 같은 모양으로 보는 옛 버전: (종류, 옛 버전) → (새 버전, 출력 포트 바꿈). 예제의 사람 승인 v1은 반려 갈래가 없는 v2와 같다
_ALIASES: dict[tuple[str, int], tuple[int, dict[str, str]]] = {
    ("human.approval", 1): (2, {"approval": "approved"}),
}


def _one(graph: Graph, node_type: str, required: bool = False) -> Any:
    found = [n for n in graph.nodes if n.type == node_type]
    if len(found) > 1 or (required and not found):
        raise _NotStages(node_type)
    return found[0] if found else None


def _into(graph: Graph, node_id: str, port: str) -> Any:
    edges = [e for e in graph.edges if e.loop is None and e.target.node == node_id and e.target.port == port]
    if len(edges) != 1:
        raise _NotStages(f"{node_id}.{port}")
    return edges[0]


DEFAULT_LOOPS = 2


def _loop_into(graph: Graph, src: str | None, src_port: str, dst: str) -> int:
    """되돌림 상한. 그 작업이 꺼져 있으면(노드 없음) 켤 때 쓸 기본값, 노드는 있는데 되돌림이 없으면 0."""
    if src is None:
        return DEFAULT_LOOPS
    for edge in graph.edges:
        if (
            edge.loop is not None
            and edge.source.node == src
            and edge.source.port == src_port
            and edge.target.node == dst
        ):
            return edge.loop.max_iterations
    return 0


def _chain(graph: Graph, node_id: str) -> tuple[Any, list[str], list[str]]:
    """AI 작업 노드의 실행기 입력에서 거슬러 올라가 (실행기 노드, 스킬 id들, 스킬 노드 id들)."""
    skills: list[str] = []
    skill_nodes: list[str] = []
    current = node_id
    seen = {node_id}
    while True:
        source = graph.node(_into(graph, current, "runner").source.node)
        if source is None or source.id in seen:
            raise _NotStages("runner chain")
        seen.add(source.id)
        if source.type == "runner.select":
            return source, list(reversed(skills)), list(reversed(skill_nodes))
        if source.type != "skill.attach":
            raise _NotStages("runner chain")
        ids = source.params.get("skills")
        if not isinstance(ids, list) or len(ids) != 1:
            raise _NotStages("skill node")
        skills.append(str(ids[0]))
        skill_nodes.append(source.id)
        current = source.id


def _param(node: Any, key: str, default: Any) -> Any:
    return node.params.get(key, default) if node is not None else default


def _read_trigger(graph: Graph) -> tuple[TriggerStage, str]:
    trigger = [n for n in graph.nodes if n.type in ("trigger.manual", "trigger.issue_label")]
    if len(trigger) != 1:
        raise _NotStages("trigger")
    node = trigger[0]
    if node.type == "trigger.manual":
        return TriggerStage(kind="manual", defaultRepo=str(node.params.get("defaultRepo", ""))), node.id
    stage = TriggerStage(
        kind="label",
        repo=str(node.params.get("repo", "")),
        label=str(node.params.get("label", "autoco")),
        pollMinutes=int(node.params.get("pollMinutes", 5)),
    )
    return stage, node.id


def _chain_roles(
    roles: dict[str, str], d_runner: Any, i_runner: Any, d_skills: list[str], i_skills: list[str]
) -> None:
    """실행기·스킬 노드의 역할. 설계·구현이 실행기 노드 하나를 같이 쓰면 `runner`."""
    shared = i_runner is not None and i_runner.id == d_runner.id
    roles[d_runner.id] = "runner" if shared else "design-runner"
    if i_runner is not None and not shared:
        roles[i_runner.id] = "impl-runner"
    for prefix, ids in (("design", d_skills), ("impl", i_skills)):
        for i, node_id in enumerate(ids, start=1):
            if node_id in roles:
                raise _NotStages("shared skill node")
            roles[node_id] = f"{prefix}-skill-{i}"


def _read(graph: Graph) -> tuple[Stages, dict[str, str]]:
    """그래프에서 단계 설정과 노드 역할(원래 id → 만든 그래프의 id)을 읽는다. 모양이 맞는지는 `infer_stages`가 다시 본다."""
    roles: dict[str, str] = {}
    trig, trigger_id = _read_trigger(graph)
    roles[trigger_id] = "trigger"
    roles[_one(graph, "github.clone", required=True).id] = "clone"

    design = _one(graph, "ai.design", required=True)
    roles[design.id] = "design"
    d_runner, d_skills, d_skill_nodes = _chain(graph, design.id)

    approvals = [n for n in graph.nodes if n.type == "human.approval"]
    design_approve = next((n for n in approvals if _into_or_none(graph, n.id, "spec") == design.id), None)
    merge_approve = next((n for n in approvals if n is not design_approve), None)
    if len(approvals) - (design_approve is not None) - (merge_approve is not None) > 0:
        raise _NotStages("approvals")

    implement = _one(graph, "ai.implement")
    review = _one(graph, "ai.review")
    check = _one(graph, "check.run")
    pr = _one(graph, "github.pr")
    ci = _one(graph, "github.wait_ci")
    pr_feedback = _one(graph, "github.pr_feedback")
    merge = _one(graph, "github.merge")

    i_runner, i_skills, i_skill_nodes = (
        _chain(graph, implement.id) if implement is not None else (None, [], [])
    )
    _chain_roles(roles, d_runner, i_runner, d_skill_nodes, i_skill_nodes)
    for node, role in (
        (design_approve, "design-approve"),
        (implement, "implement"),
        (review, "review"),
        (check, "check"),
        (pr, "pr"),
        (ci, "ci"),
        (pr_feedback, "pr-feedback"),
        (merge_approve, "merge-approve"),
        (merge, "merge"),
    ):
        if node is not None:
            roles[node.id] = role

    impl_id = implement.id if implement is not None else ""
    stages = Stages(
        trigger=trig,
        design=DesignStage(
            runner=d_runner.params.get("runner", "claude"),
            model=str(d_runner.params.get("model", "")),
            skills=d_skills,
            language=design.params.get("language", "auto"),
            extraInstructions=str(design.params.get("extraInstructions", "")),
            approval=design_approve is not None,
            maxLoops=_loop_into(graph, design_approve.id if design_approve else None, "rejected", design.id),
        ),
        implement=ImplementStage(
            enabled=implement is not None,
            runner=_param(i_runner, "runner", "claude"),
            model=str(_param(i_runner, "model", "")),
            skills=i_skills,
            extraInstructions=str(_param(implement, "extraInstructions", "")),
            maxTurns=int(_param(implement, "maxTurns", 80)),
            review=review is not None,
            reviewBlockOn=_param(review, "blockOn", "blocker"),
            maxLoops=_loop_into(graph, review.id if review else None, "changes", impl_id),
        ),
        test=TestStage(
            enabled=check is not None,
            maxLoops=_loop_into(graph, check.id if check else None, "failed", impl_id),
        ),
        pr=PrStage(
            enabled=pr is not None,
            draft=bool(_param(pr, "draft", False)),
            docPath=pr.params.get("docPath") if pr is not None else None,
            branchPrefix=pr.params.get("branchPrefix") if pr is not None else None,
            waitCi=ci is not None,
            ciPollSeconds=int(_param(ci, "pollSeconds", 60)),
            ciTimeoutMinutes=int(_param(ci, "timeoutMinutes", 60)),
            prFeedback=pr_feedback is not None,
            feedbackPollMinutes=int(_param(pr_feedback, "pollMinutes", 5)),
            feedbackTimeoutHours=int(_param(pr_feedback, "timeoutHours", 24)),
            maxLoops=_pr_loops(graph, ci, pr_feedback, impl_id),
        ),
        merge=MergeStage(enabled=merge is not None, method=_param(merge, "method", "merge")),
    )
    return stages, roles


def _pr_loops(graph: Graph, ci: Any, pr_feedback: Any, impl_id: str) -> int:
    found = [
        _loop_into(graph, n.id, port, impl_id)
        for n, port in ((ci, "failed"), (pr_feedback, "feedback"))
        if n is not None
    ]
    return max(found) if found else DEFAULT_LOOPS


def _into_or_none(graph: Graph, node_id: str, port: str) -> str | None:
    edges = [e for e in graph.edges if e.loop is None and e.target.node == node_id and e.target.port == port]
    return edges[0].source.node if len(edges) == 1 else None


def _normal_params(registry: NodeRegistry, node_type: str, version: int, params: dict[str, Any]) -> Any:
    definition = registry.get(node_type, version)
    if definition is None:
        raise _NotStages(node_type)
    try:
        return definition.spec.params_model.model_validate(params).model_dump(mode="json")
    except ValidationError:
        raise _NotStages(f"{node_type} params") from None


def _shape(
    graph: Graph, registry: NodeRegistry, roles: dict[str, str] | None
) -> tuple[set[tuple[Any, ...]], set[tuple[Any, ...]]]:
    """노드(역할·종류·버전·속성)와 연결(역할·포트·되돌림 상한)의 집합. `roles`가 없으면 id가 곧 역할(만든 그래프)."""
    role = (lambda node_id: roles[node_id]) if roles is not None else (lambda node_id: node_id)
    nodes: set[tuple[Any, ...]] = set()
    renames: dict[str, dict[str, str]] = {}
    for node in graph.nodes:
        version = node.type_version
        alias = _ALIASES.get((node.type, version)) if roles is not None else None
        if alias is not None:
            version, renames[node.id] = alias
        if roles is not None and node.id not in roles:
            raise _NotStages(f"extra node {node.id}")
        params = _normal_params(registry, node.type, version, node.params)
        nodes.add((role(node.id), node.type, version, repr(sorted(params.items()))))
    edges: set[tuple[Any, ...]] = set()
    for edge in graph.edges:
        port = renames.get(edge.source.node, {}).get(edge.source.port, edge.source.port)
        loop = edge.loop.max_iterations if edge.loop is not None else None
        edges.add((role(edge.source.node), port, role(edge.target.node), edge.target.port, loop))
    return nodes, edges


def infer_stages(graph: Graph, registry: NodeRegistry) -> Stages | None:
    """그래프를 단계 블록으로 나타낼 수 있으면 그 단계 설정, 아니면 None."""
    found = infer_stages_with_roles(graph, registry)
    return found[0] if found is not None else None


def infer_stages_with_roles(graph: Graph, registry: NodeRegistry) -> tuple[Stages, dict[str, str]] | None:
    """`infer_stages`와 같고, 원래 노드 id → 단계 설정이 만드는 노드 id(블록을 가리는 데 쓴다)도 돌려준다.
    실행 그래프(예제를 저장하기 전에 만든 실행 등)의 단계 상태를 블록에 모을 때 쓴다."""
    try:
        stages, roles = _read(graph)
        compiled = compile_stages(stages)
        if len(compiled.nodes) != len(graph.nodes) or len(compiled.edges) != len(graph.edges):
            return None
        if _shape(compiled, registry, None) != _shape(graph, registry, roles):
            return None
        return stages, roles
    except (_NotStages, ValidationError, KeyError, TypeError, ValueError):
        return None
