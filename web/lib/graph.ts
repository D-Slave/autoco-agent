// 흐름 그래프 편집 규칙(계약 2장·3장). 서버가 저장 때 같은 규칙으로 다시 검사한다.

import { defaultsOf, parseFormSchema } from "@/lib/schema";
import type { Graph, GraphEdge, GraphNode, Issue, NodeTypeSpec, PortTypeInfo } from "@/lib/types";

export const NODE_ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;
export const RULE_NODE_LIMIT = 50;

/** 되돌림 상한 기본값·범위(P1 설계 3.2). */
export const LOOP_DEFAULT = 2;
export const LOOP_MIN = 1;
export const LOOP_MAX = 5;
export const LOOP_LIMIT = 4;

export const IN_PREFIX = "in:";
export const OUT_PREFIX = "out:";

export function inHandle(port: string): string {
  return IN_PREFIX + port;
}

export function outHandle(port: string): string {
  return OUT_PREFIX + port;
}

export function portOfHandle(handle: string | null | undefined, prefix: string): string | null {
  if (!handle || !handle.startsWith(prefix)) return null;
  return handle.slice(prefix.length);
}

export function edgeKey(edge: GraphEdge): string {
  return `${edge.from.node}:${edge.from.port}->${edge.to.node}:${edge.to.port}`;
}

export type NodeTypeIndex = Map<string, NodeTypeSpec>;

export function typeKey(type: string, typeVersion: number): string {
  return `${type}@${typeVersion}`;
}

export function indexNodeTypes(types: NodeTypeSpec[]): NodeTypeIndex {
  const index: NodeTypeIndex = new Map();
  for (const spec of types) index.set(typeKey(spec.type, spec.typeVersion), spec);
  return index;
}

export function specOf(index: NodeTypeIndex, node: Pick<GraphNode, "type" | "typeVersion">): NodeTypeSpec | undefined {
  return index.get(typeKey(node.type, node.typeVersion));
}

export function portTypeTitle(portTypes: PortTypeInfo[], type: string): string {
  return portTypes.find((p) => p.type === type)?.title ?? type;
}

export interface ConnectionRequest {
  source: string;
  sourceHandle: string | null | undefined;
  target: string;
  targetHandle: string | null | undefined;
}

export type ConnectionCheck = { ok: true; edge: GraphEdge } | { ok: false; reason: string };

/**
 * 출력 포트 → 입력 포트, 같은 타입끼리만, 입력 포트 하나에 연결 하나.
 * 되돌림 입력(`loopTarget`)으로 이으면 되돌림 연결(상한 기본 2)이 된다. 앞 노드로 가는지는 서버 검증이 본다.
 */
export function checkConnection(
  graph: Graph,
  index: NodeTypeIndex,
  portTypes: PortTypeInfo[],
  request: ConnectionRequest,
): ConnectionCheck {
  const fromPort = portOfHandle(request.sourceHandle, OUT_PREFIX);
  const toPort = portOfHandle(request.targetHandle, IN_PREFIX);
  if (fromPort === null || toPort === null) return { ok: false, reason: "출력 포트에서 입력 포트로만 이을 수 있습니다" };
  if (request.source === request.target) return { ok: false, reason: "같은 노드끼리는 이을 수 없습니다" };
  const sourceNode = graph.nodes.find((n) => n.id === request.source);
  const targetNode = graph.nodes.find((n) => n.id === request.target);
  if (!sourceNode || !targetNode) return { ok: false, reason: "없는 노드입니다" };
  const sourceSpec = specOf(index, sourceNode);
  const targetSpec = specOf(index, targetNode);
  if (!sourceSpec || !targetSpec) return { ok: false, reason: "알 수 없는 노드 종류입니다" };
  const output = sourceSpec.outputs.find((p) => p.name === fromPort);
  const input = targetSpec.inputs.find((p) => p.name === toPort);
  if (!output || !input) return { ok: false, reason: "노드에 없는 포트입니다" };
  if (output.type !== input.type) {
    return {
      ok: false,
      reason: `포트 타입이 다릅니다: ${portTypeTitle(portTypes, output.type)} → ${portTypeTitle(portTypes, input.type)}`,
    };
  }
  if (graph.edges.some((e) => e.to.node === targetNode.id && e.to.port === input.name)) {
    return { ok: false, reason: "이 입력 포트에는 이미 연결이 있습니다(입력 하나에 연결 하나)" };
  }
  const edge: GraphEdge = { from: { node: sourceNode.id, port: output.name }, to: { node: targetNode.id, port: input.name } };
  if (input.loopTarget === true) {
    if (graph.edges.filter((e) => e.loop).length >= LOOP_LIMIT) {
      return { ok: false, reason: `되돌림 연결은 흐름 하나에 ${LOOP_LIMIT}개까지입니다` };
    }
    edge.loop = { maxIterations: LOOP_DEFAULT };
  }
  return { ok: true, edge };
}

/**
 * 노드 종류에서 새 id를 만든다(`ai.design` → `design`, 겹치면 `design-2`).
 * 실행기 노드처럼 입력 없이 도는 노드는 앞 이름을 쓴다(`runner.select` → `runner`).
 */
export function nextNodeId(graph: Graph, type: string, source = false): string {
  const parts = type.split(".");
  const last = (source ? parts[0] : parts.pop()) ?? "node";
  const base = last.replace(/[^A-Za-z0-9_-]/g, "-").slice(0, 56) || "node";
  const used = new Set(graph.nodes.map((n) => n.id));
  if (!used.has(base)) return base;
  for (let i = 2; ; i += 1) {
    const candidate = `${base}-${i}`;
    if (!used.has(candidate)) return candidate;
  }
}

export type AddNodeResult = { ok: true; graph: Graph; nodeId: string } | { ok: false; reason: string };

export function addNode(
  graph: Graph,
  index: NodeTypeIndex,
  spec: NodeTypeSpec,
  position: { x: number; y: number },
): AddNodeResult {
  if (graph.nodes.length >= RULE_NODE_LIMIT) return { ok: false, reason: `노드는 ${RULE_NODE_LIMIT}개까지 둘 수 있습니다` };
  if (spec.trigger && hasTrigger(graph, index)) {
    return { ok: false, reason: "시작(트리거) 노드는 흐름에 하나만 둘 수 있습니다" };
  }
  const parsed = parseFormSchema(spec.paramsSchema);
  const id = nextNodeId(graph, spec.type, spec.source === true);
  const node: GraphNode = {
    id,
    type: spec.type,
    typeVersion: spec.typeVersion,
    params: parsed ? defaultsOf(parsed.schema) : {},
    position: { x: Math.round(position.x), y: Math.round(position.y) },
  };
  return { ok: true, graph: { ...graph, nodes: [...graph.nodes, node] }, nodeId: id };
}

export function hasTrigger(graph: Graph, index: NodeTypeIndex): boolean {
  return graph.nodes.some((n) => specOf(index, n)?.trigger === true);
}

export function removeNode(graph: Graph, nodeId: string): Graph {
  return {
    nodes: graph.nodes.filter((n) => n.id !== nodeId),
    edges: graph.edges.filter((e) => e.from.node !== nodeId && e.to.node !== nodeId),
  };
}

export function removeEdge(graph: Graph, key: string): Graph {
  return { ...graph, edges: graph.edges.filter((e) => edgeKey(e) !== key) };
}

/** 되돌림 연결의 상한을 바꾼다(1~5로 맞춘다). 되돌림이 아닌 연결은 그대로. */
export function setLoopMax(graph: Graph, key: string, maxIterations: number): Graph {
  const value = Math.min(LOOP_MAX, Math.max(LOOP_MIN, Math.round(maxIterations)));
  return {
    ...graph,
    edges: graph.edges.map((e) => (edgeKey(e) === key && e.loop ? { ...e, loop: { maxIterations: value } } : e)),
  };
}

export function moveNode(graph: Graph, nodeId: string, position: { x: number; y: number }): Graph {
  return {
    ...graph,
    nodes: graph.nodes.map((n) =>
      n.id === nodeId ? { ...n, position: { x: Math.round(position.x), y: Math.round(position.y) } } : n,
    ),
  };
}

export function setParams(graph: Graph, nodeId: string, params: Record<string, unknown>): Graph {
  return { ...graph, nodes: graph.nodes.map((n) => (n.id === nodeId ? { ...n, params } : n)) };
}

export interface IssueIndex {
  byNode: Map<string, Issue[]>;
  byEdge: Map<number, Issue[]>;
  general: Issue[];
}

export function indexIssues(issues: Issue[]): IssueIndex {
  const byNode = new Map<string, Issue[]>();
  const byEdge = new Map<number, Issue[]>();
  const general: Issue[] = [];
  for (const issue of issues) {
    if (issue.edgeIndex !== null) byEdge.set(issue.edgeIndex, [...(byEdge.get(issue.edgeIndex) ?? []), issue]);
    if (issue.nodeId !== null) byNode.set(issue.nodeId, [...(byNode.get(issue.nodeId) ?? []), issue]);
    if (issue.edgeIndex === null && issue.nodeId === null) general.push(issue);
  }
  return { byNode, byEdge, general };
}

/** 팔레트 묶음 순서(계약 2장, 실행기는 맨 위: 설계 P3 6장). 모르는 묶음은 뒤에. */
export const CATEGORY_ORDER = ["runner", "trigger", "github", "ai", "check", "human"];
export const CATEGORY_TITLES: Record<string, string> = {
  runner: "실행기",
  trigger: "시작",
  github: "GitHub",
  ai: "AI 작업",
  check: "검사",
  human: "사람",
};

/** 라벨 트리거(켜 두면 서버가 라벨을 읽어 실행한다. 사람이 실행하지 않는다). */
export const LABEL_TRIGGER = "trigger.issue_label";

export function groupByCategory(types: NodeTypeSpec[]): { category: string; title: string; types: NodeTypeSpec[] }[] {
  const groups = new Map<string, NodeTypeSpec[]>();
  for (const spec of types) groups.set(spec.category, [...(groups.get(spec.category) ?? []), spec]);
  const rank = (c: string) => {
    const i = CATEGORY_ORDER.indexOf(c);
    return i === -1 ? CATEGORY_ORDER.length : i;
  };
  return [...groups.entries()]
    .sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b))
    .map(([category, list]) => ({ category, title: CATEGORY_TITLES[category] ?? category, types: list }));
}

/** 실행기 노드 종류(입력 없이 돌고 실행기를 내는 노드, 옛 버전 아님). */
export function runnerNodeSpec(index: NodeTypeIndex): NodeTypeSpec | undefined {
  let best: NodeTypeSpec | undefined;
  for (const spec of index.values()) {
    if (spec.source !== true || spec.deprecated === true || !spec.outputs.some((p) => p.type === "runner")) continue;
    if (!best || spec.typeVersion > best.typeVersion) best = spec;
  }
  return best;
}

/**
 * 옛 AI 작업 노드(속성에 실행기가 있고 실행기 입력이 없음)면, 실행기 입력을 받는 가장 새 버전(설계 P3 5장). 아니면 undefined.
 */
export function runnerUpgradeOf(index: NodeTypeIndex, node: GraphNode): NodeTypeSpec | undefined {
  const spec = specOf(index, node);
  if (!spec || spec.inputs.some((p) => p.type === "runner")) return undefined;
  if (!parseFormSchema(spec.paramsSchema)?.schema.properties.runner) return undefined;
  let best: NodeTypeSpec | undefined;
  for (const candidate of index.values()) {
    if (candidate.type !== node.type || candidate.deprecated === true || candidate.typeVersion <= node.typeVersion) continue;
    if (!candidate.inputs.some((p) => p.type === "runner")) continue;
    if (!best || candidate.typeVersion > best.typeVersion) best = candidate;
  }
  return best;
}

export type ConvertResult = { ok: true; graph: Graph; converted: number; added: number } | { ok: false; reason: string };

/**
 * "실행기 노드로 바꾸기"(설계 P3 5장): 옛 AI 작업 노드마다 실행기·모델 조합의 실행기 노드를 잇고(조합이 같으면 하나를 같이 쓴다,
 * 같은 조합의 실행기 노드가 이미 있으면 그것을), 노드를 새 버전으로 올린다. 새 버전에 없는 속성(실행기·모델)은 뺀다.
 * 저장은 사용자가 한다.
 */
export function convertToRunnerNodes(graph: Graph, index: NodeTypeIndex): ConvertResult {
  const runnerSpec = runnerNodeSpec(index);
  const output = runnerSpec?.outputs.find((p) => p.type === "runner");
  if (!runnerSpec || !output) return { ok: false, reason: "이 서버에는 실행기 노드가 없습니다" };
  const targets = graph.nodes.flatMap((node) => {
    const target = runnerUpgradeOf(index, node);
    return target ? [{ node, target }] : [];
  });
  if (targets.length === 0) return { ok: false, reason: "바꿀 옛 AI 작업 노드가 없습니다" };

  const comboKey = (runner: unknown, model: unknown) => `${String(runner)}\u0000${typeof model === "string" ? model : ""}`;
  const runnerIds = new Map<string, string>();
  for (const node of graph.nodes) {
    if (node.type === runnerSpec.type && node.typeVersion === runnerSpec.typeVersion) {
      const key = comboKey(node.params.runner, node.params.model);
      if (!runnerIds.has(key)) runnerIds.set(key, node.id);
    }
  }
  const next: Graph = { nodes: [...graph.nodes], edges: [...graph.edges] };
  let added = 0;
  for (const { node, target } of targets) {
    const oldParsed = parseFormSchema(specOf(index, node)?.paramsSchema);
    const old = { ...(oldParsed ? defaultsOf(oldParsed.schema) : {}), ...node.params };
    const runner = typeof old.runner === "string" ? old.runner : "";
    const model = typeof old.model === "string" ? old.model : "";
    const key = comboKey(runner, model);
    let runnerId = runnerIds.get(key);
    if (runnerId === undefined) {
      if (next.nodes.length >= RULE_NODE_LIMIT) return { ok: false, reason: `노드는 ${RULE_NODE_LIMIT}개까지라 실행기 노드를 더할 수 없습니다` };
      runnerId = nextNodeId(next, runnerSpec.type, true);
      next.nodes.push({
        id: runnerId,
        type: runnerSpec.type,
        typeVersion: runnerSpec.typeVersion,
        params: { runner, model },
        position: { x: node.position.x, y: node.position.y + 220 },
      });
      runnerIds.set(key, runnerId);
      added += 1;
    }
    const parsed = parseFormSchema(target.paramsSchema);
    const keep = new Set([
      ...Object.keys(parsed?.schema.properties ?? {}),
      ...(parsed?.skillFields ?? []).map((f) => f.name),
      ...(parsed?.listFields ?? []).map((f) => f.name),
    ]);
    const params = Object.fromEntries(Object.entries(node.params).filter(([name]) => keep.has(name)));
    next.nodes = next.nodes.map((n) => (n.id === node.id ? { ...n, typeVersion: target.typeVersion, params } : n));
    const input = target.inputs.find((p) => p.type === "runner");
    if (input && !next.edges.some((e) => e.to.node === node.id && e.to.port === input.name)) {
      next.edges.push({ from: { node: runnerId, port: output.name }, to: { node: node.id, port: input.name } });
    }
  }
  return { ok: true, graph: next, converted: targets.length, added };
}

/** 처음 실행 때 서버가 넣는 예제 흐름과 같은 모양(지웠을 때 다시 만들기용). */
export const EXAMPLE_FLOW_NAME = "이슈 → 설계 → 승인 → 설계 PR";

export function exampleGraph(): Graph {
  const node = (id: string, type: string, x: number, typeVersion = 1, params: Record<string, unknown> = {}, y = 0): GraphNode => ({
    id,
    type,
    typeVersion,
    params,
    position: { x, y },
  });
  const edge = (a: string, ap: string, b: string, bp: string): GraphEdge => ({ from: { node: a, port: ap }, to: { node: b, port: bp } });
  return {
    nodes: [
      node("trigger", "trigger.manual", 0),
      node("clone", "github.clone", 260),
      node("runner", "runner.select", 260, 1, { runner: "claude", model: "" }, 220),
      node("design", "ai.design", 520, 4),
      node("approve", "human.approval", 780),
      node("pr", "github.pr", 1040, 2),
    ],
    edges: [
      edge("trigger", "issue", "clone", "issue"),
      edge("trigger", "issue", "design", "issue"),
      edge("clone", "repo", "design", "repo"),
      edge("runner", "runner", "design", "runner"),
      edge("design", "spec", "approve", "spec"),
      edge("clone", "repo", "pr", "repo"),
      edge("design", "spec", "pr", "spec"),
      edge("approve", "approval", "pr", "approval"),
    ],
  };
}
