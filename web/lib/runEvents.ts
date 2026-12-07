// 실행 상세 상태와 SSE 이벤트 적용(계약 4장 `GET /api/runs/{id}/events`).

import { isRecord } from "@/lib/api";
import { isTerminalRun, type LogEvent, type RunDetail, type RunStatus, type RunSummary, type Step } from "@/lib/types";

/** 화면에 들고 있는 로그 상한(오래된 것부터 버린다). */
export const MAX_LOGS = 5000;

export type StreamStatus = "idle" | "connecting" | "open" | "reconnecting" | "ended";

export interface RunViewState {
  run: RunDetail | null;
  logs: LogEvent[];
  /** 받은 이벤트 id 중 가장 큰 값(다시 붙을 때 `?after=`) */
  lastEventId: number;
  stream: StreamStatus;
  droppedLogs: number;
}

export const initialRunViewState: RunViewState = {
  run: null,
  logs: [],
  lastEventId: 0,
  stream: "idle",
  droppedLogs: 0,
};

export type RunViewAction =
  | { type: "loaded"; run: RunDetail }
  | { type: "stream"; status: StreamStatus }
  | { type: "sse"; event: string; data: unknown; id: number | null }
  | { type: "step-updated"; step: Step }
  | { type: "cancel-requested"; runId: string };

const SUMMARY_KEYS: readonly (keyof RunSummary)[] = [
  "id",
  "flowId",
  "flowName",
  "flowVersion",
  "status",
  "inputs",
  "cancelRequested",
  "createdAt",
  "startedAt",
  "finishedAt",
];

/**
 * 단계 하나를 바꾼다. `steps`는 노드마다 현재(가장 큰) 회차만 들고(P1 API 3.1), 새 회차가 오면 지난 단계는 `history`로 옮긴다.
 */
function replaceStep(run: RunDetail, step: Step): RunDetail {
  if (run.steps.some((s) => s.id === step.id)) {
    return { ...run, steps: run.steps.map((s) => (s.id === step.id ? step : s)) };
  }
  const history = run.history ?? [];
  if (history.some((s) => s.id === step.id)) {
    return { ...run, history: history.map((s) => (s.id === step.id ? step : s)) };
  }
  const current = run.steps.find((s) => s.nodeId === step.nodeId);
  if (!current) return { ...run, steps: [...run.steps, step] };
  if ((step.iteration ?? 0) > (current.iteration ?? 0)) {
    return { ...run, steps: run.steps.map((s) => (s.nodeId === step.nodeId ? step : s)), history: [...history, current] };
  }
  // 지난 회차 단계가 늦게 왔다
  return { ...run, history: [...history, step] };
}

/** 지금 단계들의 가장 큰 회차(되돌림이 일어나면 커진다). */
export function maxIteration(run: RunDetail | null): number {
  return (run?.steps ?? []).reduce((m, s) => Math.max(m, s.iteration ?? 0), 0);
}

function isStep(value: unknown): value is Step {
  return isRecord(value) && typeof value.id === "string" && typeof value.nodeId === "string" && typeof value.status === "string";
}

function isLog(value: unknown): value is LogEvent {
  return isRecord(value) && typeof value.id === "number" && typeof value.kind === "string" && typeof value.text === "string";
}

function mergeSummary(run: RunDetail, summary: Record<string, unknown>): RunDetail {
  if (summary.id !== run.id) return run;
  const next: RunDetail = { ...run };
  const target = next as unknown as Record<string, unknown>;
  for (const key of SUMMARY_KEYS) {
    if (key in summary) target[key] = summary[key];
  }
  return next;
}

function applySse(state: RunViewState, event: string, data: unknown, id: number | null): RunViewState {
  // 다시 붙을 때 이미 받은 이벤트가 또 오면 버린다(end는 id가 없다)
  if (id !== null && id <= state.lastEventId) return state;
  const lastEventId = id !== null ? id : state.lastEventId;
  if (!isRecord(data)) return { ...state, lastEventId };
  switch (event) {
    case "log": {
      if (!isLog(data)) return { ...state, lastEventId };
      const logs = [...state.logs, data];
      const overflow = Math.max(0, logs.length - MAX_LOGS);
      return {
        ...state,
        lastEventId,
        logs: overflow > 0 ? logs.slice(overflow) : logs,
        droppedLogs: state.droppedLogs + overflow,
      };
    }
    case "step": {
      if (!state.run || !isStep(data.step)) return { ...state, lastEventId };
      return { ...state, lastEventId, run: replaceStep(state.run, data.step) };
    }
    case "run": {
      if (!state.run || !isRecord(data.run)) return { ...state, lastEventId };
      return { ...state, lastEventId, run: mergeSummary(state.run, data.run) };
    }
    case "end": {
      const status = typeof data.status === "string" ? (data.status as RunStatus) : null;
      const run = state.run && status ? { ...state.run, status } : state.run;
      return { ...state, lastEventId, run, stream: "ended" };
    }
    default:
      return { ...state, lastEventId };
  }
}

export function runViewReducer(state: RunViewState, action: RunViewAction): RunViewState {
  switch (action.type) {
    case "loaded":
      // 늦게 도착한 응답(예: 취소 요청 응답, 다시 읽기)이 SSE로 이미 받은 끝 상태를 되돌리지 않게 한다
      if (state.run?.id === action.run.id && isTerminalRun(state.run.status) && !isTerminalRun(action.run.status)) {
        return state;
      }
      return { ...state, run: action.run };
    case "cancel-requested":
      // 취소 응답은 요청 순간의 사본이라 단계 상태는 SSE를 따른다. 요청했다는 표시만 바꾼다
      if (!state.run || state.run.id !== action.runId) return state;
      return { ...state, run: { ...state.run, cancelRequested: true } };
    case "stream":
      // 끝난 스트림은 다시 연결 상태로 돌리지 않는다
      if (state.stream === "ended") return state;
      return { ...state, stream: action.status };
    case "sse":
      return applySse(state, action.event, action.data, action.id);
    case "step-updated":
      return state.run ? { ...state, run: replaceStep(state.run, action.step) } : state;
  }
}

/** EventSource 메시지의 lastEventId를 정수로(없거나 숫자가 아니면 null). */
export function parseEventId(raw: string): number | null {
  if (!/^\d+$/.test(raw)) return null;
  const value = Number(raw);
  return Number.isSafeInteger(value) ? value : null;
}

export function parseEventData(raw: string): unknown {
  try {
    return JSON.parse(raw) as unknown;
  } catch {
    return null;
  }
}

/** 다시 붙기 대기 시간(밀리초): 1초부터 두 배씩, 30초까지. */
export function reconnectDelay(attempt: number): number {
  return Math.min(30_000, 1000 * 2 ** Math.max(0, Math.min(attempt, 5)));
}

export function eventsUrl(runId: string, after: number): string {
  const base = `/api/runs/${encodeURIComponent(runId)}/events`;
  return after > 0 ? `${base}?after=${after}` : base;
}
