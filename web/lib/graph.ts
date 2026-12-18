// 흐름 그래프 편집 규칙(계약 2장·3장). 서버가 저장 때 같은 규칙으로 다시 검사한다.

import { defaultsOf, parseFormSchema } from "@/lib/schema";
import { SKILL_REASON_TEXT, skillIdsFrom } from "@/lib/skills";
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
  const id = nextNodeId(graph, spec.type, placesLikeRunner(spec));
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

/** 팔레트 묶음 순서(계약 2장, 실행기는 맨 위: 설계 P3 6장, 스킬은 그 아래: P4 2장). 모르는 묶음은 뒤에. */
export const CATEGORY_ORDER = ["runner", "skill", "trigger", "github", "ai", "check", "human"];
export const CATEGORY_TITLES: Record<string, string> = {
  runner: "실행기",
  skill: "스킬",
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

/** 실행기 노드·스킬 노드: id는 종류 앞 이름(`runner`, `skill`), 눌러 더하면 흐름 아래 왼쪽에 놓는다. */
export function placesLikeRunner(spec: Pick<NodeTypeSpec, "source" | "skillRelay">): boolean {
  return spec.source === true || spec.skillRelay === true;
}

/** 스킬 노드 종류(가장 새 버전, 옛 버전 아님). */
export function skillNodeSpec(index: NodeTypeIndex): NodeTypeSpec | undefined {
  let best: NodeTypeSpec | undefined;
  for (const spec of index.values()) {
    if (spec.skillRelay !== true || spec.deprecated === true) continue;
    if (!best || spec.typeVersion > best.typeVersion) best = spec;
  }
  return best;
}

export interface ChainSkillRef {
  skillId: string;
  /** 그 스킬을 붙인 스킬 노드 */
  nodeId: string;
  /** 그 스킬 노드에서 AI 작업 노드 쪽으로 나가는 연결 */
  edgeIndex: number;
}

export interface RunnerChainInfo {
  /** 실행기 쪽부터 차례로(같은 스킬이 두 번 있어도 그대로) */
  skills: ChainSkillRef[];
  /** 줄 끝 실행기 노드(없으면 null) */
  runnerNodeId: string | null;
}

/** AI 작업 노드의 `runner` 입력에서 거슬러 올라가며 스킬 노드를 모은다(서버 `skill_chain.runner_chain`과 같은 규칙, P4 2.1). */
export function runnerChainOf(graph: Graph, index: NodeTypeIndex, nodeId: string): RunnerChainInfo {
  const nodes = new Map(graph.nodes.map((n) => [n.id, n]));
  const into = (id: string) => graph.edges.findIndex((e) => !e.loop && e.to.node === id && e.to.port === "runner");
  const collected: ChainSkillRef[] = [];
  const visited = new Set([nodeId]);
  let edgeIndex = into(nodeId);
  while (edgeIndex !== -1) {
    const source = nodes.get(graph.edges[edgeIndex].from.node);
    if (!source || visited.has(source.id)) break;
    visited.add(source.id);
    const spec = specOf(index, source);
    if (!spec) break;
    if (spec.skillRelay !== true) return { skills: collected.reverse(), runnerNodeId: spec.source === true ? source.id : null };
    const ids = skillIdsFrom(source.params.skills);
    for (const id of [...ids].reverse()) collected.push({ skillId: id, nodeId: source.id, edgeIndex });
    edgeIndex = into(source.id);
  }
  return { skills: collected.reverse(), runnerNodeId: null };
}

/** 붙일 스킬 id(순서대로, 중복은 처음 것만). */
export function chainSkillIds(chain: RunnerChainInfo): string[] {
  return [...new Set(chain.skills.map((s) => s.skillId))];
}

/** 스킬 노드에서 줄을 따라 내려가 닿는 AI 작업 노드(스킬을 줄에서 받는 새 버전). */
export function aiNodesFed(graph: Graph, index: NodeTypeIndex, nodeId: string): GraphNode[] {
  const found: GraphNode[] = [];
  const seen = new Set<string>([nodeId]);
  const queue = [nodeId];
  while (queue.length > 0) {
    const current = queue.shift() as string;
    for (const edge of graph.edges) {
      if (edge.loop || edge.from.node !== current || edge.to.port !== "runner" || seen.has(edge.to.node)) continue;
      const target = graph.nodes.find((n) => n.id === edge.to.node);
      const spec = target ? specOf(index, target) : undefined;
      if (!target || !spec) continue;
      seen.add(target.id);
      if (spec.skillRelay === true) queue.push(target.id);
      else if (spec.skillsFromRunner === true) found.push(target);
    }
  }
  return found;
}

/**
 * 옛 모양 AI 작업 노드면 바꿀 새 버전(설계 P3 5장·P4 5장), 아니면 undefined.
 * 옛 모양: 속성에서 실행기를 고르는 버전(P3 전), 또는 실행기 입력은 있지만 스킬을 속성에서 고르는 버전(P4 전).
 */
export function upgradeOf(index: NodeTypeIndex, node: GraphNode): NodeTypeSpec | undefined {
  const spec = specOf(index, node);
  if (!spec || spec.deprecated !== true) return undefined;
  const hasRunnerInput = spec.inputs.some((p) => p.type === "runner");
  const runnerParam = Boolean(parseFormSchema(spec.paramsSchema)?.schema.properties.runner);
  if (hasRunnerInput ? spec.skillsFromRunner === true : !runnerParam) return undefined;
  let best: NodeTypeSpec | undefined;
  for (const candidate of index.values()) {
    if (candidate.type !== node.type || candidate.deprecated === true || candidate.typeVersion <= node.typeVersion) continue;
    if (!candidate.inputs.some((p) => p.type === "runner")) continue;
    if (!best || candidate.typeVersion > best.typeVersion) best = candidate;
  }
  return best;
}

export type ConvertResult =
  | { ok: true; graph: Graph; converted: number; added: number; skillNodes: number }
  | { ok: false; reason: string };

const NODE_GAP = 240;

/**
 * "새 노드 모양으로 바꾸기"(설계 P3 5장·P4 5장). 옛 AI 작업 노드마다:
 * - 실행기 입력이 없으면 실행기·모델 조합의 실행기 노드를 잇는다(조합이 같으면 하나를 같이 쓴다, 같은 조합의 실행기 노드가 이미 있으면 그것을).
 * - 새 버전이 스킬을 줄에서 받으면, 속성의 스킬을 같은 순서의 스킬 노드 줄로 만들어 실행기와 노드 사이에 끼운다(같은 실행기·같은 스킬 목록이면 줄을 같이 쓴다).
 * - 노드를 새 버전으로 올리고 새 버전에 없는 속성(실행기·모델·스킬)은 뺀다. 저장은 사용자가 한다.
 */
export function convertToNewNodes(graph: Graph, index: NodeTypeIndex): ConvertResult {
  const runnerSpec = runnerNodeSpec(index);
  const output = runnerSpec?.outputs.find((p) => p.type === "runner");
  if (!runnerSpec || !output) return { ok: false, reason: "이 서버에는 실행기 노드가 없습니다" };
  const skillSpec = skillNodeSpec(index);
  const skillIn = skillSpec?.inputs.find((p) => p.type === "runner");
  const skillOut = skillSpec?.outputs.find((p) => p.type === "runner");
  const targets = graph.nodes.flatMap((node) => {
    const target = upgradeOf(index, node);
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
  const full = () => next.nodes.length >= RULE_NODE_LIMIT;
  const chainEnds = new Map<string, { node: string; port: string }>();
  let added = 0;
  let skillNodes = 0;
  for (const { node, target } of targets) {
    const oldParsed = parseFormSchema(specOf(index, node)?.paramsSchema);
    const old = { ...(oldParsed ? defaultsOf(oldParsed.schema) : {}), ...node.params };
    const input = target.inputs.find((p) => p.type === "runner");
    if (!input) continue;

    // 1. 실행기 줄의 시작: 이미 이은 줄이 있으면 그것, 없으면 실행기 노드
    const existing = next.edges.find((e) => e.to.node === node.id && e.to.port === input.name);
    let start: { node: string; port: string };
    let madeRunner = false;
    if (existing) {
      start = existing.from;
    } else {
      const runner = typeof old.runner === "string" ? old.runner : "";
      const model = typeof old.model === "string" ? old.model : "";
      const key = comboKey(runner, model);
      let runnerId = runnerIds.get(key);
      if (runnerId === undefined) {
        if (full()) return { ok: false, reason: `노드는 ${RULE_NODE_LIMIT}개까지라 실행기 노드를 더할 수 없습니다` };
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
        madeRunner = true;
      }
      start = { node: runnerId, port: output.name };
    }

    // 2. 속성의 스킬을 스킬 노드 줄로
    const skills = target.skillsFromRunner === true ? skillIdsFrom(old.skills) : [];
    let end = start;
    if (skills.length > 0) {
      if (!skillSpec || !skillIn || !skillOut) return { ok: false, reason: "이 서버에는 스킬 노드가 없습니다" };
      const key = `${start.node}\u0000${start.port}\u0000${skills.join(",")}`;
      const shared = chainEnds.get(key);
      if (shared) {
        end = shared;
      } else {
        const x0 = node.position.x + (madeRunner ? NODE_GAP : 0);
        for (const [i, skillId] of skills.entries()) {
          if (full()) return { ok: false, reason: `노드는 ${RULE_NODE_LIMIT}개까지라 스킬 노드를 더할 수 없습니다` };
          const id = nextNodeId(next, skillSpec.type, true);
          next.nodes.push({
            id,
            type: skillSpec.type,
            typeVersion: skillSpec.typeVersion,
            params: { skills: [skillId] },
            position: { x: x0 + NODE_GAP * i, y: node.position.y + 220 },
          });
          next.edges.push({ from: end, to: { node: id, port: skillIn.name } });
          end = { node: id, port: skillOut.name };
          skillNodes += 1;
        }
        chainEnds.set(key, end);
      }
    }

    // 3. 새 버전으로, 새 버전에 없는 속성은 빼고
    const parsed = parseFormSchema(target.paramsSchema);
    const keep = new Set([
      ...Object.keys(parsed?.schema.properties ?? {}),
      ...(parsed?.skillFields ?? []).map((f) => f.name),
      ...(parsed?.listFields ?? []).map((f) => f.name),
    ]);
    const params = Object.fromEntries(Object.entries(node.params).filter(([name]) => keep.has(name)));
    next.nodes = next.nodes.map((n) => (n.id === node.id ? { ...n, typeVersion: target.typeVersion, params } : n));
    next.edges = next.edges.filter((e) => !(e.to.node === node.id && e.to.port === input.name));
    next.edges.push({ from: end, to: { node: node.id, port: input.name } });
  }
  return { ok: true, graph: next, converted: targets.length, added, skillNodes };
}

/** 다른 노드와 겹치지 않을 때까지 아래로 내린 자리(노드 한 칸쯤을 겹침으로 본다). */
function freeSpot(graph: Graph, start: { x: number; y: number }): { x: number; y: number } {
  const spot = { ...start };
  for (let i = 0; i < 20 && graph.nodes.some((n) => Math.abs(n.position.x - spot.x) < 220 && Math.abs(n.position.y - spot.y) < 150); i += 1) {
    spot.y += 160;
  }
  return spot;
}

export type ChainEditResult = { ok: true; graph: Graph } | { ok: false; reason: string };

/** 스킬을 줄에서 받는 AI 작업 노드의 실행기 입력 포트 이름(아니면 null). */
function runnerInputOf(index: NodeTypeIndex, node: GraphNode | undefined): string | null {
  const spec = node ? specOf(index, node) : undefined;
  if (!spec || spec.skillsFromRunner !== true) return null;
  return spec.inputs.find((p) => p.type === "runner")?.name ?? null;
}

/**
 * AI 작업 노드 속성의 "스킬 붙이기": 그 노드의 실행기 입력 바로 앞에 스킬 노드를 하나 끼운다.
 * 이 노드로 들어오는 연결만 바꾸니, 같은 실행기를 쓰는 다른 AI 작업 노드에는 붙지 않는다.
 */
export function attachSkill(graph: Graph, index: NodeTypeIndex, nodeId: string, skillId: string): ChainEditResult {
  const target = graph.nodes.find((n) => n.id === nodeId);
  const port = runnerInputOf(index, target);
  const skillSpec = skillNodeSpec(index);
  const skillIn = skillSpec?.inputs.find((p) => p.type === "runner");
  const skillOut = skillSpec?.outputs.find((p) => p.type === "runner");
  if (!target || port === null) return { ok: false, reason: "실행기 줄에서 스킬을 받는 AI 작업 노드가 아닙니다" };
  if (!skillSpec || !skillIn || !skillOut) return { ok: false, reason: "이 서버에는 스킬 노드가 없습니다" };
  const incoming = graph.edges.findIndex((e) => !e.loop && e.to.node === nodeId && e.to.port === port);
  if (incoming === -1) return { ok: false, reason: "실행기 입력을 먼저 이으세요" };
  if (chainSkillIds(runnerChainOf(graph, index, nodeId)).includes(skillId)) return { ok: false, reason: "이미 붙은 스킬입니다" };
  if (graph.nodes.length >= RULE_NODE_LIMIT) return { ok: false, reason: `노드는 ${RULE_NODE_LIMIT}개까지 둘 수 있습니다` };
  const from = graph.edges[incoming].from;
  const source = graph.nodes.find((n) => n.id === from.node);
  const id = nextNodeId(graph, skillSpec.type, true);
  const start = source
    ? { x: Math.round((source.position.x + target.position.x) / 2), y: Math.round((source.position.y + target.position.y) / 2) + 120 }
    : { x: target.position.x - NODE_GAP, y: target.position.y + 120 };
  const position = freeSpot(graph, start);
  return {
    ok: true,
    graph: {
      nodes: [...graph.nodes, { id, type: skillSpec.type, typeVersion: skillSpec.typeVersion, params: { skills: [skillId] }, position }],
      edges: [
        ...graph.edges.filter((_, i) => i !== incoming),
        { from, to: { node: id, port: skillIn.name } },
        { from: { node: id, port: skillOut.name }, to: { node: nodeId, port } },
      ],
    },
  };
}

/**
 * AI 작업 노드 속성의 "빼기": 줄의 스킬 노드를 지우고 그 앞뒤를 다시 잇는다.
 * 그 스킬 노드가 다른 AI 작업 노드에도 스킬을 대면 빼지 않는다(캔버스에서 직접 고친다).
 */
export function detachSkill(graph: Graph, index: NodeTypeIndex, nodeId: string, skillNodeId: string): ChainEditResult {
  const skillNode = graph.nodes.find((n) => n.id === skillNodeId);
  const spec = skillNode ? specOf(index, skillNode) : undefined;
  if (!skillNode || spec?.skillRelay !== true) return { ok: false, reason: "스킬 노드가 아닙니다" };
  const others = aiNodesFed(graph, index, skillNodeId).filter((n) => n.id !== nodeId);
  if (others.length > 0) {
    return { ok: false, reason: `이 스킬 노드는 ${others.map((n) => n.id).join(", ")}에도 스킬을 댑니다. 캔버스에서 직접 고치세요` };
  }
  const inPort = spec.inputs.find((p) => p.type === "runner")?.name;
  const incoming = graph.edges.find((e) => !e.loop && e.to.node === skillNodeId && e.to.port === inPort);
  const outgoing = graph.edges.filter((e) => !e.loop && e.from.node === skillNodeId);
  const kept = removeNode(graph, skillNodeId);
  if (!incoming) return { ok: true, graph: kept };
  const relinked = outgoing.map((e) => ({ from: incoming.from, to: e.to }));
  return { ok: true, graph: { ...kept, edges: [...kept.edges, ...relinked] } };
}

/** 검증 이슈 글: 이유가 있으면 덧붙인다. */
export function issueText(issue: Issue): string {
  const reason = issue.reason && issue.reason in SKILL_REASON_TEXT ? SKILL_REASON_TEXT[issue.reason as keyof typeof SKILL_REASON_TEXT] : undefined;
  return reason ? `${issue.message} — ${reason}` : issue.message;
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
      node("design", "ai.design", 520, 5),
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
