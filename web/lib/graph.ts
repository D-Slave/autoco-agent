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

/** 노드 종류에서 새 id를 만든다(`ai.design` → `design`, 겹치면 `design-2`). */
export function nextNodeId(graph: Graph, type: string): string {
  const last = type.split(".").pop() ?? "node";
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
  const id = nextNodeId(graph, spec.type);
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

/** 팔레트 묶음 순서(계약 2장). 모르는 묶음은 뒤에. */
export const CATEGORY_ORDER = ["trigger", "github", "ai", "check", "human"];
export const CATEGORY_TITLES: Record<string, string> = {
  trigger: "시작",
  github: "GitHub",
  ai: "AI",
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

/** 처음 실행 때 서버가 넣는 예제 흐름과 같은 모양(지웠을 때 다시 만들기용). */
export const EXAMPLE_FLOW_NAME = "이슈 → 설계 → 승인 → 설계 PR";

export function exampleGraph(): Graph {
  const node = (id: string, type: string, x: number, typeVersion = 1): GraphNode => ({ id, type, typeVersion, params: {}, position: { x, y: 0 } });
  const edge = (a: string, ap: string, b: string, bp: string): GraphEdge => ({ from: { node: a, port: ap }, to: { node: b, port: bp } });
  return {
    nodes: [
      node("trigger", "trigger.manual", 0),
      node("clone", "github.clone", 260),
      node("design", "ai.design", 520, 2),
      node("approve", "human.approval", 780),
      node("pr", "github.pr", 1040, 2),
    ],
    edges: [
      edge("trigger", "issue", "clone", "issue"),
      edge("trigger", "issue", "design", "issue"),
      edge("clone", "repo", "design", "repo"),
      edge("design", "spec", "approve", "spec"),
      edge("clone", "repo", "pr", "repo"),
      edge("design", "spec", "pr", "spec"),
      edge("approve", "approval", "pr", "approval"),
    ],
  };
}
