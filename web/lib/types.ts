// API 모양(docs/specs/2026-12-06-p0-api.md). 서버가 보내는 글(이름·이슈·모델 글·로그)은 신뢰하지 않는 글이다.

export type PortTypeName = string;

export interface PortTypeInfo {
  type: PortTypeName;
  title: string;
}

export interface PortSpec {
  name: string;
  type: PortTypeName;
  title: string;
  required: boolean;
}

export type FieldType = "string" | "integer" | "number" | "boolean";

/** 속성 스키마 한 칸(계약 2.1의 부분집합). */
export interface FieldSchema {
  type: FieldType;
  title?: string;
  description?: string;
  default?: FieldValue;
  enum?: FieldValue[];
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
  pattern?: string;
  "x-widget"?: string;
  "x-enum-titles"?: string[];
}

export interface FormSchema {
  type: "object";
  title?: string;
  properties: Record<string, FieldSchema>;
  required: string[];
  additionalProperties?: boolean;
}

export type FieldValue = string | number | boolean;
export type FormValues = Record<string, FieldValue>;

export type NodeCategory = "trigger" | "github" | "ai" | "human" | string;

export interface NodeTypeSpec {
  type: string;
  typeVersion: number;
  title: string;
  description: string;
  category: NodeCategory;
  inputs: PortSpec[];
  outputs: PortSpec[];
  permissions: string[];
  timeoutSeconds: number;
  retrySafe: boolean;
  trigger: boolean;
  human: boolean;
  paramsSchema: unknown;
  runInputsSchema: unknown;
}

export interface NodeTypesResponse {
  portTypes: PortTypeInfo[];
  nodeTypes: NodeTypeSpec[];
}

export interface GraphNode {
  id: string;
  type: string;
  typeVersion: number;
  params: Record<string, unknown>;
  position: { x: number; y: number };
}

export interface PortRef {
  node: string;
  port: string;
}

export interface GraphEdge {
  from: PortRef;
  to: PortRef;
}

export interface Graph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface Issue {
  code: string;
  message: string;
  nodeId: string | null;
  edgeIndex: number | null;
  port: string | null;
  field: string | null;
}

export interface Validation {
  valid: boolean;
  issues: Issue[];
}

export interface Flow {
  id: string;
  name: string;
  version: number;
  graph: Graph;
  validation: Validation;
  createdAt: string | null;
  updatedAt: string | null;
}

export interface FlowSummary {
  id: string;
  name: string;
  version: number;
  nodeCount: number;
  valid: boolean;
  createdAt: string | null;
  updatedAt: string | null;
}

export type RunStatus = "QUEUED" | "RUNNING" | "WAITING_HUMAN" | "SUCCEEDED" | "FAILED" | "CANCELLED" | "REJECTED";

export type StepStatus =
  | "PENDING"
  | "RUNNING"
  | "WAITING_HUMAN"
  | "SUCCEEDED"
  | "FAILED"
  | "CANCELLED"
  | "SKIPPED"
  | "REJECTED";

export interface RunSummary {
  id: string;
  flowId: string;
  flowName: string;
  flowVersion: number;
  status: RunStatus;
  inputs: Record<string, unknown>;
  cancelRequested: boolean;
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
}

export interface Usage {
  inputTokens?: number | null;
  outputTokens?: number | null;
  cacheReadInputTokens?: number | null;
  cacheCreationInputTokens?: number | null;
  costUsd?: number | null;
  durationMs?: number | null;
  numTurns?: number | null;
}

export interface Step {
  id: string;
  nodeId: string;
  nodeType: string;
  typeVersion: number;
  status: StepStatus;
  attempt: number;
  errorCode: string | null;
  errorMessage: string | null;
  outputs: Record<string, unknown> | null;
  usage: Usage | null;
  waitMessage: string | null;
  decision: string | null;
  decisionNote: string | null;
  startedAt: string | null;
  finishedAt: string | null;
}

export interface RunDetail extends RunSummary {
  graph: Graph;
  workDirRemoved: boolean;
  steps: Step[];
}

export type LogKind = "text" | "tool_call" | "tool_result" | "denied" | "system" | "worker" | "result" | string;

export interface LogEvent {
  id: number;
  runId: string;
  stepId: string | null;
  nodeId: string | null;
  at: string | null;
  kind: LogKind;
  text: string;
  tool?: string | null;
  isError?: boolean | null;
}

export interface ToolInfo {
  name: string;
  required: boolean;
  installed: boolean;
  version: string | null;
  loggedIn: boolean | null;
  /** claude만 true·false(최소 버전보다 낮으면 true, 버전을 못 읽으면 null). 다른 도구는 늘 null. */
  outdated: boolean | null;
  hint: string | null;
}

export interface EnvironmentInfo {
  os: { name: string; version: string; supported: boolean };
  python: { version: string };
  app: { version: string; port: number; concurrency: number; retentionDays: number };
  dataDir: { path: string; sizeBytes: number };
  tools: ToolInfo[];
}

export const TERMINAL_RUN_STATUSES: readonly RunStatus[] = ["SUCCEEDED", "FAILED", "CANCELLED", "REJECTED"];

export function isTerminalRun(status: RunStatus): boolean {
  return TERMINAL_RUN_STATUSES.includes(status);
}
