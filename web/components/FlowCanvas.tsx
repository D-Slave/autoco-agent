"use client";

import "@xyflow/react/dist/style.css";
import { useState, type DragEvent } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Connection,
  type Edge,
  type EdgeChange,
  type Node,
  type NodeChange,
  type NodeProps,
} from "@xyflow/react";
import { statusLabel, toneOf } from "@/lib/format";
import {
  checkConnection,
  edgeKey,
  inHandle,
  moveNode,
  outHandle,
  portTypeTitle,
  removeEdge,
  removeNode,
  specOf,
  type IssueIndex,
  type NodeTypeIndex,
} from "@/lib/graph";
import type { Graph, GraphNode, NodeTypeSpec, PortSpec, PortTypeInfo, StepStatus } from "@/lib/types";

/** 팔레트에서 끌어 오는 항목의 dataTransfer 종류(값은 노드 종류 키 `type@version`). */
export const PALETTE_MIME = "application/x-autoco-agent-node";

interface CanvasNodeData extends Record<string, unknown> {
  node: GraphNode;
  spec: NodeTypeSpec | undefined;
  portTypes: PortTypeInfo[];
  status: StepStatus | undefined;
  issueCount: number;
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
      </span>
    </div>
  );
}

/** 노드 하나. 내용은 텍스트뿐이다(이름·속성은 HTML로 그리지 않는다). */
function StepNodeView({ data, selected }: NodeProps<CanvasNode>) {
  const { node, spec, status, issueCount, portTypes } = data;
  const classes = ["canvas-node", `cat-${(spec?.category ?? "unknown").replace(/[^a-z0-9-]/g, "")}`];
  if (selected) classes.push("selected");
  if (issueCount > 0) classes.push("has-issue");
  if (status) classes.push(`tone-${toneOf(status)}`);
  return (
    <div className={classes.join(" ")} data-testid="canvas-node" data-node={node.id} data-status={status}>
      <div className="canvas-node-head">
        <span className="canvas-node-title">{spec?.title ?? node.type}</span>
        {status && <span className={`badge tone-${toneOf(status)}`}>{statusLabel(status)}</span>}
      </div>
      <div className="canvas-node-id">{node.id}</div>
      {!spec && <div className="field-error small">알 수 없는 노드 종류</div>}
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

export interface FlowCanvasProps {
  graph: Graph;
  index: NodeTypeIndex;
  portTypes: PortTypeInfo[];
  editable: boolean;
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string | null) => void;
  statusByNode?: Record<string, StepStatus>;
  issues?: IssueIndex;
  onGraphChange?: (update: (graph: Graph) => Graph) => void;
  onReject?: (reason: string) => void;
  onDropType?: (typeKey: string, position: { x: number; y: number }) => void;
  height?: string;
}

function CanvasInner({
  graph,
  index,
  portTypes,
  editable,
  selectedNodeId,
  onSelectNode,
  statusByNode,
  issues,
  onGraphChange,
  onReject,
  onDropType,
}: FlowCanvasProps) {
  const flow = useReactFlow<CanvasNode, Edge>();
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null);

  const nodes: CanvasNode[] = graph.nodes.map((node) => ({
    id: node.id,
    type: "step",
    position: node.position,
    data: {
      node,
      spec: specOf(index, node),
      portTypes,
      status: statusByNode?.[node.id],
      issueCount: issues?.byNode.get(node.id)?.length ?? 0,
    },
    selected: node.id === selectedNodeId,
    draggable: editable,
    connectable: editable,
    deletable: editable,
  }));

  const edges: Edge[] = graph.edges.map((edge, i) => {
    const key = edgeKey(edge);
    const bad = (issues?.byEdge.get(i)?.length ?? 0) > 0;
    const fromStatus = statusByNode?.[edge.from.node];
    return {
      id: key,
      source: edge.from.node,
      target: edge.to.node,
      sourceHandle: outHandle(edge.from.port),
      targetHandle: inHandle(edge.to.port),
      markerEnd: { type: MarkerType.ArrowClosed },
      className: bad ? "edge-bad" : undefined,
      animated: fromStatus === "RUNNING",
      selected: key === selectedEdge,
      selectable: editable,
      deletable: editable,
    };
  });

  const onNodesChange = (changes: NodeChange<CanvasNode>[]) => {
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
        fitView
        fitViewOptions={{ padding: 0.2 }}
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
