import type { Stages } from "@/lib/stages";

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
  /** 실행 때 채우지 않을 수 있는 출력(갈래). 같은 노드의 갈래 포트 중 하나만 채운다(P1 API 1장). */
  branch?: boolean;
  /** 되돌림 연결의 도착이 될 수 있는 입력(늘 feedback, 선택 입력). */
  loopTarget?: boolean;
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
  /** `x-widget: runner-model`(P3 API 1.3): 같은 노드의 실행기 칸 이름과 실행기별 알려진 모델. */
  "x-runner-field"?: string;
  "x-models"?: Record<string, ModelChoice[]>;
}

export interface ModelChoice {
  id: string;
  title: string;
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
  /** 스킬 칸이 있는 노드의 단계(설계 페이지 API 6장). 옛 서버 응답엔 없을 수 있다. */
  skillStage?: SkillStage | null;
  /** 옛 버전 노드(지난 흐름·실행을 그리려고 남김): 팔레트에 보이지 않는다. */
  deprecated?: boolean;
  /** 명령을 실행하는 노드(구현·검사): 외부 스킬 신뢰가 필요하고 샌드박스를 요구한다. */
  executesCommands?: boolean;
  /** 샌드박스 안에서 도는 노드. 환경 점검의 샌드박스를 못 쓰면 경고를 단다. */
  sandboxed?: boolean;
  /** 입력 없이 실행 시작 때 도는 노드(실행기 노드, P3 API 1.2). */
  source?: boolean;
  /** AI 작업 노드가 `runner` 입력의 실행기에 바라는 능력(P3 API 1.2). */
  runnerNeeds?: "readonly" | "sandbox_write" | null;
  /** 스킬 노드: `runner`를 받아 스킬을 덧붙인 `runner`를 낸다(P4 API 1.2). */
  skillRelay?: boolean;
  /** AI 작업 노드 새 버전: 스킬을 `runner` 줄(스킬 노드)에서 받는다(P4 API 1.2). */
  skillsFromRunner?: boolean;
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

export interface LoopSpec {
  maxIterations: number;
}

export interface GraphEdge {
  from: PortRef;
  to: PortRef;
  /** 있으면 되돌림 연결(뒤 노드의 feedback → 앞 노드의 feedback 입력, 상한 1~5). */
  loop?: LoopSpec;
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
  /** SKILL_UNAVAILABLE의 이유(MISSING·DISABLED·STAGE·UNTRUSTED, P4 API 2장). 옛 서버 응답엔 없다. */
  reason?: string | null;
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
  /** 라벨 트리거 흐름이 켜져 있는지(다른 트리거면 늘 false). 옛 서버엔 없을 수 있다. */
  active?: boolean;
  /** 가져온 뒤 아직 저장하지 않은 흐름. */
  imported?: boolean;
  /** 트리거 노드 종류(없으면 null). */
  trigger?: string | null;
  /** 단계 설정(저장한 것, 없으면 그래프에서 짐작한 것). 블록으로 나타낼 수 없는 흐름이면 null. 옛 서버엔 없다. */
  stages?: Stages | null;
}

export interface FlowSummary {
  id: string;
  name: string;
  version: number;
  nodeCount: number;
  valid: boolean;
  createdAt: string | null;
  updatedAt: string | null;
  active?: boolean;
  imported?: boolean;
  trigger?: string | null;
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
  /** 실행 합계(P2 API 1.1). 목록·상세에만 있고 SSE `run` 이벤트엔 없다. 모델 단계가 없으면 null */
  usage?: RunUsage | null;
  /** 시작~끝(안 끝났으면 지금까지). 시작 전이면 null */
  durationMs?: number | null;
  /** 사람 승인을 기다린 시간의 합 */
  waitingMs?: number | null;
}

export interface TokenTotals {
  inputTokens: number;
  outputTokens: number;
  cacheReadInputTokens: number;
  cacheCreationInputTokens: number;
  /** 추정값(API 가격 기준). 비용을 알려 준 단계가 없으면 null */
  costUsd: number | null;
  /** 모든 모델 단계가 비용을 알려 줬는지(Codex 단계가 섞이면 false) */
  costComplete: boolean;
}

export interface RunUsage extends TokenTotals {
  modelSteps: number;
  /** 도중까지만 센 모델 단계 수(P5). P5 전 서버 응답에는 없다 */
  partialSteps?: number;
}

export interface RunPage {
  runs: RunSummary[];
  nextCursor: string | null;
}

type BucketTotals = Omit<TokenTotals, "cacheReadInputTokens" | "cacheCreationInputTokens"> &
  Partial<Pick<TokenTotals, "cacheReadInputTokens" | "cacheCreationInputTokens">>;

export interface UsageReport {
  from: string;
  to: string;
  /** 날짜를 묶은 시간대(IANA, P5). 옛 서버엔 없다(UTC) */
  timezone?: string;
  totals: TokenTotals & { runs: number; modelSteps: number; partialSteps?: number };
  /** `date`: 그 시간대의 날짜(P5), `start`: 그날 0시(UTC ISO) */
  buckets: (BucketTotals & { date?: string; start: string; runs: number })[];
  byFlow: (BucketTotals & { flowId: string; flowName: string; runs: number })[];
  byNodeType: (BucketTotals & { nodeType: string; steps: number })[];
  /** 실행기·모델별(P3). 실행기를 남기기 전 단계는 runner·model이 null. 옛 서버엔 없다. */
  byRunner?: (BucketTotals & { runner: string | null; model: string | null; steps: number })[];
  /** 사용량 미터(P5) 전에 만든 이 기간의 실행 수와 미터를 켠 시각 */
  legacyRuns?: number;
  meterSince?: string | null;
}

export interface Usage {
  inputTokens?: number | null;
  outputTokens?: number | null;
  cacheReadInputTokens?: number | null;
  cacheCreationInputTokens?: number | null;
  costUsd?: number | null;
  durationMs?: number | null;
  numTurns?: number | null;
  /** 모델 결과가 끝까지 오지 않아(시간 초과·취소·재시작·CLI 오류) 흐름 중에 센 값(설계 P5 3.1). 비용을 모를 수 있다 */
  partial?: boolean;
  runner?: string | null;
  model?: string | null;
}

export interface Step {
  id: string;
  nodeId: string;
  nodeType: string;
  typeVersion: number;
  /** 되돌림 회차(0부터). 옛 실행엔 없을 수 있다. */
  iteration?: number;
  status: StepStatus;
  /** SKIPPED인 이유가 채워지지 않은 갈래면 true. */
  skippedBranch?: boolean;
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

export interface LoopUse {
  /** graph.edges 순번 */
  edge: number;
  used: number;
  max: number;
}

export type RunTrigger = { kind: "manual" } | { kind: "label"; label: string; actor: string; eventId: number };

export interface RunDetail extends RunSummary {
  graph: Graph;
  workDirRemoved: boolean;
  /** 노드마다 현재(가장 큰) 회차 단계만 */
  steps: Step[];
  /** 지난 회차 단계(노드 id·회차 순) */
  history?: Step[];
  loops?: LoopUse[];
  trigger?: RunTrigger | { kind: string };
}

// ── P1 포트 값(P1 API 3.3). 모델 글·검사 출력·리뷰 지적은 신뢰하지 않는 글이다.

export interface ChangedFile {
  path: string;
  added: number;
  removed: number;
  status: "added" | "modified" | "deleted" | "renamed" | string;
  binary?: boolean;
}

export interface CheckResult {
  name: string;
  phase?: "setup" | "check" | string;
  passed: boolean;
  exitCode?: number | null;
  timedOut?: boolean;
  durationMs?: number;
  outputTail?: string;
}

export interface DiffList {
  files: ChangedFile[];
  truncated: boolean;
}

export interface FileDiffText {
  path: string;
  diff: string;
  truncated: boolean;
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
  /** 실행기(P3). 실행기는 하나 이상 준비되면 되므로 하나하나는 `required`가 아니다. 옛 서버엔 없다. */
  runner?: boolean;
  installed: boolean;
  version: string | null;
  loggedIn: boolean | null;
  /** claude만 true·false(최소 버전보다 낮으면 true, 버전을 못 읽으면 null). 다른 도구는 늘 null. */
  outdated: boolean | null;
  hint: string | null;
  /** gh만: 토큰 범위(`gh auth status`의 Token scopes). 읽지 못하면(세분화 토큰 등) null. 다른 도구는 늘 null. */
  scopes?: string[] | null;
}

export interface SandboxInfo {
  kind: "sandbox-exec" | "bubblewrap" | string | null;
  available: boolean;
  version: string | null;
  checkedAt: string | null;
  checks: { name: string; passed: boolean }[];
  hint: string | null;
}

export interface PollerInfo {
  activeFlows: number;
  lastPollAt: string | null;
  rateLimitedUntil: string | null;
}

/** 릴리스 묶음이면 `release`, git clone이면 `git`(P2 API 6장). */
export type InstallKind = "release" | "git";

/** 업데이트 확인이 꺼진 까닭(P2 API 4장). */
export type UpdateDisabledReason = "setting" | "env" | "git" | "host";

/** `GET /api/update`. 꺼져 있거나 한 번도 못 읽었으면 latest·newer·url은 null. */
export interface UpdateReport {
  current: string;
  latest: string | null;
  newer: boolean | null;
  url: string | null;
  checkedAt: string | null;
  enabled: boolean;
  disabledReason: UpdateDisabledReason | null;
  dismissed: boolean;
}

/** `GET /api/app`: 화면 아래 버전. */
export interface AppInfo {
  version: string;
  install: InstallKind;
}

export interface EnvironmentInfo {
  os: { name: string; version: string; supported: boolean };
  /** P1. 옛 서버엔 없을 수 있다. */
  sandbox?: SandboxInfo;
  poller?: PollerInfo;
  python: { version: string };
  /** `install`은 P2 태스크 4. 옛 서버엔 없을 수 있다. */
  app: { version: string; install?: InstallKind; port: number; concurrency: number; retentionDays: number };
  dataDir: { path: string; sizeBytes: number };
  tools: ToolInfo[];
}

export const TERMINAL_RUN_STATUSES: readonly RunStatus[] = ["SUCCEEDED", "FAILED", "CANCELLED", "REJECTED"];

export function isTerminalRun(status: RunStatus): boolean {
  return TERMINAL_RUN_STATUSES.includes(status);
}

// ── 설계 페이지·스킬(docs/specs/2026-12-06-design-page-api.md). 스킬 이름·설명·내용은 신뢰하지 않는 글이다.

export type SkillStage = "design" | "implement" | "review" | "test";
export type SkillSourceKind = "BUILTIN" | "UPLOAD" | "LOCAL_CLAUDE" | "GITHUB" | "MARKETPLACE";

export interface SkillSourceInfo {
  uploadedAt?: string | null;
  name?: string;
  importedAt?: string | null;
  repo?: string;
  path?: string;
  commitSha?: string;
  ref?: string | null;
  fetchedAt?: string | null;
  url?: string;
  sourceId?: string;
  marketplace?: string;
  plugin?: string;
}

export interface Skill {
  id: string;
  name: string;
  description: string;
  sourceKind: SkillSourceKind;
  source: SkillSourceInfo;
  license: string | null;
  stages: SkillStage[];
  trustedStages: SkillStage[];
  contentHash: string;
  enabled: boolean;
  builtin: boolean;
  version: number;
  fileCount: number;
  totalSize: number;
  createdAt: string | null;
  updatedAt: string | null;
}

export interface SkillFile {
  path: string;
  size: number;
  content: string;
}

export interface SkillDetail extends Skill {
  files: SkillFile[];
}

export type SkippedReason = "NOT_MARKDOWN" | "HIDDEN" | "NOT_REGULAR" | "TOO_DEEP" | "INVALID_PATH" | string;

export interface SkippedFile {
  path: string;
  reason: SkippedReason;
}

export interface SaveResult {
  skill: SkillDetail;
  skipped: SkippedFile[];
  updated: boolean;
}

export interface LocalSkill {
  name: string;
  title: string;
  description: string;
  valid: boolean;
  importedSkillId: string | null;
}

export interface LocalSkillsResponse {
  available: boolean;
  skills: LocalSkill[];
}

export interface GithubSearchItem {
  repo: string;
  path: string;
  name: string;
  url: string;
  stars: number | null;
  license: string | null;
  pushedAt: string | null;
  description: string | null;
  installedSkillId: string | null;
}

export interface GithubSearchResponse {
  items: GithubSearchItem[];
  page: number;
  totalCount: number;
  hasMore: boolean;
}

export interface SkillPreview {
  repo: string;
  path: string;
  commitSha: string;
  contentHash: string;
  name: string;
  description: string;
  license: string | null;
  stars: number | null;
  url: string;
  files: SkillFile[];
  skipped: SkippedFile[];
  totalSize: number;
  existingSkillId: string | null;
}

export interface FileDiff {
  path: string;
  status: "added" | "removed" | "modified";
  diff: string;
}

export interface CheckUpdateResponse {
  skillId: string;
  changed: boolean;
  current: { commitSha: string; contentHash: string };
  latest: SkillPreview;
  diff: FileDiff[];
}

export interface MarketplaceSource {
  id: string;
  repo: string;
  name: string;
  kind: "marketplace" | "collection";
  pluginCount: number;
  skillCount: number;
  fetchedAt: string | null;
  fetchedCommit: string | null;
  url: string;
  createdAt: string | null;
}

export interface MarketplacePlugin {
  name: string;
  description: string;
  supported: boolean;
  reason: string | null;
  repo: string | null;
  commitSha: string | null;
  skillCount: number;
}

export interface MarketplaceSkill {
  plugin: string;
  name: string;
  repo: string;
  path: string;
  commitSha: string;
  installedSkillId: string | null;
}

export interface SourceSkillsResponse {
  source: MarketplaceSource;
  plugins: MarketplacePlugin[];
  skills: MarketplaceSkill[];
}

export type DesignLanguage = "auto" | "ko" | "en";

export interface DesignSettings {
  flowId: string | null;
  runner: string;
  model: string;
  skills: string[];
  language: DesignLanguage;
  docPath: string;
  version: number;
}

export interface DesignOptions {
  runner: string;
  model: string;
  skills: string[];
  language: DesignLanguage;
  extraInstructions: string;
}

export interface DesignRunSkill {
  id: string;
  name: string;
  contentHash: string;
  available: boolean;
}

export interface DesignRunSummary extends RunSummary {
  designTitle: string | null;
  prUrl: string | null;
  design: DesignOptions & { flowId: string };
  skills: DesignRunSkill[];
}

// ── P2 알림(P2 API 2장). Slack 주소는 어떤 응답에도 없다. ──
export type NotificationEvent =
  | "waitingHuman"
  | "failed"
  | "succeeded"
  | "rejectedOrCancelled"
  | "labelTriggered"
  | "budgetExceeded"
  | "budgetWarning";
export type SlackProblem = "missing" | "bad_url" | "bad_permissions" | "not_owner" | "symlink" | "too_large";

export interface NotificationSettings {
  events: Record<NotificationEvent, boolean>;
  channels: {
    desktop: { enabled: boolean; available: boolean; tool: string | null; hint: string | null };
    slack: {
      enabled: boolean;
      configured: boolean;
      source: "env" | "file" | null;
      suffix: string | null;
      problem: SlackProblem | null;
      envFile: string;
    };
  };
  lastFailure: { channel: "desktop" | "slack"; at: string; detail: string } | null;
}

// ── P2 시작하기(P2 API 3장). `fix`는 사용자가 터미널에서 칠 명령(화면은 복사만 한다). ──
export type SetupKey = "claude" | "gh" | "sandbox" | "gitIdentity" | "repoCheck" | "notifications";

export interface SetupItem {
  key: SetupKey;
  status: "ok" | "action" | "optional";
  title: string;
  detail: string | null;
  fix: string | null;
}

export interface SetupReport {
  items: SetupItem[];
  done: boolean;
}

export type RepoCheckKey = "exists" | "push" | "defaultBranch" | "checksConfig" | "label" | "localChecksConfig";

/** 로컬 `.autoco-agent.yml` 줄의 상태(P4 API 5장). */
export type LocalConfigState = "same" | "differs" | "localOnly" | "missing" | "invalid" | "unreadable" | "skipped";

export interface RepoCheckResult {
  repo: string;
  checks: { key: RepoCheckKey; passed: boolean | null; detail: string | null; state?: LocalConfigState }[];
  setupHosts: string[];
  passed: boolean;
}

/** 등록한 레포(P4 API 5장). */
export interface Repo {
  id: string;
  repo: string;
  title: string;
  /** 내 컴퓨터의 레포 폴더(읽기만). 없으면 null */
  localPath: string | null;
  createdAt: string;
  lastCheckedAt: string | null;
  lastPassed: boolean | null;
  lastCheck: RepoCheckResult | null;
  /** 이 컴퓨터의 승인 대기·진행 중 실행 수(목록 API만). */
  runs?: { waiting: number; active: number };
  /** 앱에 저장한 검사 설정이 있는지(레포에 .autoco-agent.yml이 없어도 검사 실행이 돈다). */
  appChecks?: boolean;
}

/** `GET /api/repos/{id}/checks-config`: 앱에 저장한 검사 설정(없으면 package.json으로 만든 초안). */
export interface ChecksConfigResponse {
  repo: string;
  file: string;
  text: string | null;
  suggestion: string | null;
}

/** 이슈 보드의 실행 하나(이 컴퓨터에서 그 이슈로 돌린 것). */
export interface IssueRun {
  id: string;
  flowId: string;
  flowName: string;
  status: RunStatus;
  createdAt: string | null;
  finishedAt: string | null;
  pr: { url: string; number: number | null } | null;
  /** 노드마다 가장 큰 회차의 단계 상태(이슈 상세 API만). */
  steps?: { nodeId: string; nodeType: string; typeVersion: number; status: StepStatus; iteration: number }[];
}

/** GitHub 이슈 하나(본문 없음) + 최근 실행(최근 순). */
export interface BoardIssue {
  number: number;
  title: string;
  state: "open" | "closed";
  url: string | null;
  labels: string[];
  author: string;
  comments: number;
  updatedAt: string | null;
  runs: IssueRun[];
}

export interface IssueDetail {
  repo: Repo;
  issue: BoardIssue & { body: string };
}

export interface IssueBoard {
  repo: Repo;
  state: "open" | "closed" | "all";
  issues: BoardIssue[];
  truncated: boolean;
}

export interface FolderEntry {
  name: string;
  path: string;
  isRepo: boolean;
}

/** `GET /api/fs/folders`: 홈 아래 폴더 한 단계. */
export interface FolderListing {
  path: string;
  home: string;
  parent: string | null;
  isRepo: boolean;
  folders: FolderEntry[];
  truncated: boolean;
}

/** `POST /api/repos/inspect`: 폴더의 origin에서 알아낸 레포. */
export interface RepoInspect {
  path: string;
  repo: string;
  branch: string | null;
}
