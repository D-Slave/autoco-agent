"use client";

import "@xyflow/react/dist/style.css";
import { useEffect, useRef, useState, type DragEvent } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useInternalNode,
  useReactFlow,
  useUpdateNodeInternals,
  type Connection,
  type Edge,
  type EdgeChange,
  type Node,
  type NodeChange,
  type NodeProps,
} from "@xyflow/react";
import { statusLabel, toneOf } from "@/lib/format";
import {
  chainSkillIds,
  checkConnection,
  edgeKey,
  inHandle,
  moveNode,
  outHandle,
  portTypeTitle,
  removeEdge,
  removeNode,
  runnerChainOf,
  specOf,
  type IssueIndex,
  type NodeTypeIndex,
} from "@/lib/graph";
import { RUNNER_STATE_TEXT, runnerState, runnerSummary } from "@/lib/runners";
import { skillIdsFrom, sourceText } from "@/lib/skills";
import type { Graph, GraphEdge, GraphNode, LoopUse, NodeTypeSpec, PortSpec, PortTypeInfo, Skill, StepStatus, ToolInfo } from "@/lib/types";

/** 큰 캔버스 높이(흐름 편집·실행·이슈 화면): 화면 높이에 맞춰 늘리되 적어도 48rem. 옆 칸도 같은 높이까지(globals.css). */
export const CANVAS_HEIGHT = "max(48rem, calc(100vh - 13rem))";

/** 팔레트에서 끌어 오는 항목의 dataTransfer 종류(값은 노드 종류 키 `type@version`). */
export const PALETTE_MIME = "application/x-autoco-agent-node";

interface CanvasNodeData extends Record<string, unknown> {
  node: GraphNode;
  spec: NodeTypeSpec | undefined;
  portTypes: PortTypeInfo[];
  status: StepStatus | undefined;
  issueCount: number;
  iteration: number;
  sandboxWarning: boolean;
  /** 실행기 노드: 고른 실행기·모델과 환경 점검 상태(모르면 null) */
  runner: { title: string; model: string; state: ReturnType<typeof runnerState> } | null;
  /** 스킬 노드: 고른 스킬 이름·출처(목록을 모르면 id 앞부분, 안 골랐으면 null) */
  skill: { name: string; source: string; known: boolean } | null | undefined;
  /** 줄에서 스킬을 받는 AI 작업 노드: 붙는 스킬 수 */
  skillCount: number | undefined;
}

type CanvasNode = Node<CanvasNodeData, "step">;

function portClass(type: string): string {
  return `port-${type.toLowerCase().replace(/[^a-z0-9-]/g, "")}`;
}

function PortRow({ port, side, portTypes }: { port: PortSpec; side: "in" | "out"; portTypes: PortTypeInfo[] }) {
  const typeTitle = portTypeTitle(portTypes, port.type);
  return (
    <div className={`port-row port-row-${side}`} title={`${port.title} (${typeTitle})`}>
      <Handle
        id={side === "in" ? inHandle(port.name) : outHandle(port.name)}
        type={side === "in" ? "target" : "source"}
        position={side === "in" ? Position.Left : Position.Right}
        className={`port-handle ${portClass(port.type)}`}
        data-port={port.name}
        data-port-type={port.type}
      />
      <span className="port-label">
        {port.title}
        {side === "in" && port.required && <span className="required">*</span>}
        <span className="port-type">{typeTitle}</span>
        {side === "out" && port.branch && <span className="port-tag" title="갈래: 실행 때 갈래 포트 중 하나만 채웁니다">갈래</span>}
        {side === "in" && port.loopTarget && <span className="port-tag" title="되돌림 연결을 받는 입력">↺</span>}
      </span>
    </div>
  );
}

/** 노드 하나. 내용은 텍스트뿐이다(이름·속성은 HTML로 그리지 않는다). */
function StepNodeView({ id, data, selected }: NodeProps<CanvasNode>) {
  const { node, spec, status, issueCount, portTypes, iteration, sandboxWarning, runner, skill, skillCount } = data;
  // React Flow는 노드 크기를 우리가 넘긴 노드 객체(`measured`)에서만 가져온다. 잰 직후 크기를 저장하기 전의 노드 목록이
  // 적용되면 크기와 연결점 위치(handleBounds)가 지워지고, 화면 크기가 그대로라 다시 재지 않아 노드가 숨거나 연결선이
  // 하나도 그려지지 않는다(Linux CI에서 가끔). 크기나 연결점이 비면 다시 재게 한다. 포트가 바뀔 때도 다시 잰다
  const internal = useInternalNode<CanvasNode>(id);
  const ready = Boolean(internal?.measured?.width && internal?.measured?.height && internal?.internals.handleBounds);
  const updateNodeInternals = useUpdateNodeInternals();
  const handles = [...(spec?.inputs ?? []).map((p) => `i:${p.name}`), ...(spec?.outputs ?? []).map((p) => `o:${p.name}`)].join(",");
  useEffect(() => {
    updateNodeInternals(id);
  }, [id, handles, updateNodeInternals]);
  useEffect(() => {
    if (!ready) updateNodeInternals(id);
  }, [id, ready, updateNodeInternals]);
  const classes = ["canvas-node", `cat-${(spec?.category ?? "unknown").replace(/[^a-z0-9-]/g, "")}`];
  if (selected) classes.push("selected");
  if (issueCount > 0) classes.push("has-issue");
  if (status) classes.push(`tone-${toneOf(status)}`);
  if (status === "SKIPPED") classes.push("skipped");
  return (
    <div className={classes.join(" ")} data-testid="canvas-node" data-node={node.id} data-status={status}>
      <div className="canvas-node-head">
        <span className="canvas-node-title">{spec?.title ?? node.type}</span>
        {status && <span className={`badge tone-${toneOf(status)}`}>{statusLabel(status)}</span>}
      </div>
      <div className="canvas-node-id">
        {node.id}
        {iteration > 0 && <span className="iteration-tag">회차 {iteration + 1}</span>}
      </div>
      {runner && (
        <div className="canvas-node-runner small" data-testid="runner-summary">
          <span>
            {runner.title} · {runner.model}
          </span>
          {runner.state && (
            <span className={`runner-state runner-state-${runner.state}`} data-runner-state={runner.state}>
              {RUNNER_STATE_TEXT[runner.state]}
            </span>
          )}
        </div>
      )}
      {skill !== undefined && (
        <div className="canvas-node-skill small" data-testid="skill-summary">
          {skill === null ? (
            <span className="warn-text">스킬을 고르세요</span>
          ) : (
            <>
              <span className="skill-name">{skill.name}</span>
              {skill.source && <span className="muted"> · {skill.source}</span>}
            </>
          )}
        </div>
      )}
      {skillCount !== undefined && skillCount > 0 && (
        <div className="canvas-node-skills small" data-testid="skill-count">
          <span className="badge tone-neutral">스킬 {skillCount}</span>
        </div>
      )}
      {!spec && <div className="field-error small">알 수 없는 노드 종류</div>}
      {sandboxWarning && <div className="warn-text small">샌드박스를 쓸 수 없어 시작하지 않습니다</div>}
      {issueCount > 0 && <div className="field-error small">문제 {issueCount}개</div>}
      <div className="canvas-node-ports">
        <div>
          {(spec?.inputs ?? []).map((port) => (
            <PortRow key={port.name} port={port} side="in" portTypes={portTypes} />
          ))}
        </div>
        <div>
          {(spec?.outputs ?? []).map((port) => (
            <PortRow key={port.name} port={port} side="out" portTypes={portTypes} />
          ))}
        </div>
      </div>
    </div>
  );
}

const NODE_TYPES = { step: StepNodeView };

function canvasSkill(spec: NodeTypeSpec | undefined, node: GraphNode, skills: Skill[] | undefined): CanvasNodeData["skill"] {
  if (spec?.skillRelay !== true) return undefined;
  const [id] = skillIdsFrom(node.params.skills);
  if (id === undefined) return null;
  const found = skills?.find((s) => s.id === id);
  if (found) return { name: found.name, source: sourceText(found), known: true };
  return { name: skills ? `없는 스킬(${id.slice(0, 8)})` : `스킬 ${id.slice(0, 8)}`, source: "", known: false };
}

function canvasRunner(spec: NodeTypeSpec | undefined, node: GraphNode, tools: ToolInfo[] | undefined): CanvasNodeData["runner"] {
  const summary = spec ? runnerSummary(spec, node) : null;
  return summary ? { title: summary.title, model: summary.model, state: runnerState(tools, summary.runner) } : null;
}

/** 연결 글: 갈래 포트에서 나가면 그 갈래 이름, 되돌림이면 ↺와 상한(실행 상세는 쓴 횟수/상한). */
export function edgeLabel(edge: GraphEdge, graph: Graph, index: NodeTypeIndex, use?: LoopUse): string {
  const source = graph.nodes.find((n) => n.id === edge.from.node);
  const port = source ? specOf(index, source)?.outputs.find((p) => p.name === edge.from.port) : undefined;
  const parts: string[] = [];
  if (port?.branch) parts.push(port.title);
  if (edge.loop) parts.push(use ? `↺ ${use.used}/${use.max}` : `↺ 최대 ${edge.loop.maxIterations}`);
  return parts.join(" ");
}

export interface FlowCanvasProps {
  graph: Graph;
  index: NodeTypeIndex;
  portTypes: PortTypeInfo[];
  editable: boolean;
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string | null) => void;
  statusByNode?: Record<string, StepStatus>;
  /** 노드별 현재 회차(실행 상세) */
  iterationByNode?: Record<string, number>;
  /** 되돌림 연결별 쓴 횟수(실행 상세) */
  loops?: LoopUse[];
  /** 환경 점검의 샌드박스를 못 쓸 때 샌드박스 노드에 경고를 단다 */
  sandboxUnavailable?: boolean;
  /** 환경 점검의 도구 목록: 실행기 노드에 설치·로그인 상태를 단다 */
  tools?: ToolInfo[];
  /** 내 스킬 목록: 스킬 노드에 이름·출처를 단다(없으면 id 앞부분) */
  skills?: Skill[];
  /** 고른 연결(edgeKey). 주면 부모가 들고 있다 */
  selectedEdge?: string | null;
  onSelectEdge?: (key: string | null) => void;
  issues?: IssueIndex;
  onGraphChange?: (update: (graph: Graph) => Graph) => void;
  onReject?: (reason: string) => void;
  onDropType?: (typeKey: string, position: { x: number; y: number }) => void;
  height?: string;
  /** 바뀌면 흐름 전체가 보이게 다시 맞춘다(실행기 노드로 바꾸기처럼 노드가 한꺼번에 늘 때) */
  fitKey?: number;
}

function CanvasInner({
  graph,
  index,
  portTypes,
  editable,
  selectedNodeId,
  onSelectNode,
  statusByNode,
  iterationByNode,
  loops,
  sandboxUnavailable,
  tools,
  skills,
  selectedEdge: controlledEdge,
  onSelectEdge,
  issues,
  onGraphChange,
  onReject,
  onDropType,
  fitKey,
}: FlowCanvasProps) {
  const flow = useReactFlow<CanvasNode, Edge>();
  const [ownEdge, setOwnEdge] = useState<string | null>(null);
  // 노드는 늘 새 객체로 넘긴다(제어 모드). 잰 크기를 들고 있다가 함께 넘기지 않으면, 실행 상태가 바뀌어 다시 그릴 때
  // React Flow가 크기를 잃고 노드를 숨긴 채 둔다(visibility: hidden)
  const [sizes, setSizes] = useState<Record<string, { width: number; height: number }>>({});
  // 흐름 전체가 보이게 맞추기: 처음 그릴 때와 fitKey가 바뀔 때. React Flow의 `fitView` 속성은 첫 크기 재기 묶음에서
  // 바로 맞춰서, 그 묶음에 노드 일부만 있으면 그 노드에 최대로 확대된 채 열린다. 그래서 모든 노드를 잰 뒤에 맞춘다
  // 마지막으로 맞춘 fitKey(처음은 아직 맞추지 않음)
  const fitted = useRef<number | null>(null);
  const fitTarget = fitKey ?? 0;
  const allMeasured = graph.nodes.every((node) => sizes[node.id] !== undefined);
  useEffect(() => {
    if (fitted.current === fitTarget || !allMeasured) return;
    fitted.current = fitTarget;
    void flow.fitView({ padding: 0.2 });
  }, [fitTarget, allMeasured, flow]);
  const selectedEdge = onSelectEdge ? (controlledEdge ?? null) : ownEdge;
  const setSelectedEdge = (key: string | null) => (onSelectEdge ? onSelectEdge(key) : setOwnEdge(key));

  const nodes: CanvasNode[] = graph.nodes.map((node) => ({
    id: node.id,
    type: "step",
    position: node.position,
    data: {
      node,
      spec: specOf(index, node),
      runner: canvasRunner(specOf(index, node), node, tools),
      skill: canvasSkill(specOf(index, node), node, skills),
      skillCount: specOf(index, node)?.skillsFromRunner === true ? chainSkillIds(runnerChainOf(graph, index, node.id)).length : undefined,
      portTypes,
      status: statusByNode?.[node.id],
      issueCount: issues?.byNode.get(node.id)?.length ?? 0,
      iteration: iterationByNode?.[node.id] ?? 0,
      sandboxWarning: sandboxUnavailable === true && specOf(index, node)?.sandboxed === true,
    },
    selected: node.id === selectedNodeId,
    measured: sizes[node.id],
    draggable: editable,
    connectable: editable,
    deletable: editable,
  }));

  const edges: Edge[] = graph.edges.map((edge, i) => {
    const key = edgeKey(edge);
    const bad = (issues?.byEdge.get(i)?.length ?? 0) > 0;
    const fromStatus = statusByNode?.[edge.from.node];
    const classes = [bad ? "edge-bad" : "", edge.loop ? "edge-loop" : "", fromStatus === "SKIPPED" ? "edge-skipped" : ""].filter(Boolean);
    const label = edgeLabel(edge, graph, index, loops?.find((l) => l.edge === i));
    return {
      id: key,
      source: edge.from.node,
      target: edge.to.node,
      sourceHandle: outHandle(edge.from.port),
      targetHandle: inHandle(edge.to.port),
      markerEnd: { type: MarkerType.ArrowClosed },
      className: classes.length ? classes.join(" ") : undefined,
      style: edge.loop ? { strokeDasharray: "6 4" } : undefined,
      label: label || undefined,
      labelBgPadding: [4, 2] as [number, number],
      labelBgBorderRadius: 4,
      animated: fromStatus === "RUNNING",
      selected: key === selectedEdge,
      selectable: editable,
      deletable: editable,
    };
  });

  const onNodesChange = (changes: NodeChange<CanvasNode>[]) => {
    const measured = changes.flatMap((c) => (c.type === "dimensions" && c.dimensions ? [[c.id, c.dimensions] as const] : []));
    if (measured.length > 0) {
      setSizes((current) => {
        const next = { ...current };
        for (const [id, size] of measured) next[id] = { width: size.width, height: size.height };
        return next;
      });
    }
    for (const change of changes) {
      if (change.type === "select" && change.selected) onSelectNode(change.id);
      if (!editable || !onGraphChange) continue;
      if (change.type === "position" && change.position) {
        const { id, position } = change;
        onGraphChange((g) => moveNode(g, id, position));
      }
      if (change.type === "remove") {
        const { id } = change;
        onGraphChange((g) => removeNode(g, id));
        if (selectedNodeId === id) onSelectNode(null);
      }
    }
  };

  const onEdgesChange = (changes: EdgeChange<Edge>[]) => {
    for (const change of changes) {
      if (change.type === "select") setSelectedEdge(change.selected ? change.id : null);
      if (change.type === "remove" && editable && onGraphChange) {
        const { id } = change;
        onGraphChange((g) => removeEdge(g, id));
      }
    }
  };

  const onConnect = (connection: Connection) => {
    if (!editable || !onGraphChange) return;
    const result = checkConnection(graph, index, portTypes, connection);
    if (!result.ok) {
      onReject?.(result.reason);
      return;
    }
    const edge = result.edge;
    onGraphChange((g) => ({ ...g, edges: [...g.edges, edge] }));
  };

  const onDragOver = (event: DragEvent<HTMLDivElement>) => {
    if (!editable || !event.dataTransfer.types.includes(PALETTE_MIME)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    if (!editable || !onDropType) return;
    const key = event.dataTransfer.getData(PALETTE_MIME);
    if (!key) return;
    event.preventDefault();
    onDropType(key, flow.screenToFlowPosition({ x: event.clientX, y: event.clientY }));
  };

  return (
    <div className="canvas-drop" onDragOver={onDragOver} onDrop={onDrop}>
      <ReactFlow<CanvasNode, Edge>
        nodes={nodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        onNodeClick={(_, node) => onSelectNode(node.id)}
        onPaneClick={() => {
          onSelectNode(null);
          setSelectedEdge(null);
        }}
        nodesDraggable={editable}
        nodesConnectable={editable}
        edgesReconnectable={false}
        elementsSelectable
        deleteKeyCode={editable ? ["Delete", "Backspace"] : null}
        minZoom={0.2}
        maxZoom={2}
      >
        <Background />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}

export function FlowCanvas(props: FlowCanvasProps) {
  return (
    <div
      className="canvas"
      style={{ height: props.height ?? "32rem" }}
      data-testid="flow-canvas"
      data-editable={props.editable ? "true" : "false"}
    >
      <ReactFlowProvider>
        <CanvasInner {...props} />
      </ReactFlowProvider>
    </div>
  );
}
