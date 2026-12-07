import { describe, expect, it } from "vitest";
import {
  eventsUrl,
  initialRunViewState,
  MAX_LOGS,
  maxIteration,
  parseEventId,
  reconnectDelay,
  runViewReducer,
  type RunViewAction,
  type RunViewState,
} from "@/lib/runEvents";
import type { RunDetail, Step } from "@/lib/types";

function step(id: string, nodeId: string, status: Step["status"]): Step {
  return {
    id,
    nodeId,
    nodeType: "human.approval",
    typeVersion: 1,
    status,
    attempt: 1,
    errorCode: null,
    errorMessage: null,
    outputs: null,
    usage: null,
    waitMessage: null,
    decision: null,
    decisionNote: null,
    startedAt: null,
    finishedAt: null,
  };
}

const RUN: RunDetail = {
  id: "r1",
  flowId: "f1",
  flowName: "flow",
  flowVersion: 1,
  status: "QUEUED",
  inputs: { repo: "octo/hello", issue: 1 },
  cancelRequested: false,
  createdAt: null,
  startedAt: null,
  finishedAt: null,
  graph: { nodes: [], edges: [] },
  workDirRemoved: false,
  steps: [step("s1", "trigger", "PENDING"), step("s2", "approve", "PENDING")],
};

function apply(state: RunViewState, ...actions: RunViewAction[]): RunViewState {
  return actions.reduce(runViewReducer, state);
}

const loaded = apply(initialRunViewState, { type: "loaded", run: RUN });

describe("runViewReducer", () => {
  it("applies step, run and log events in order", () => {
    const state = apply(
      loaded,
      { type: "sse", event: "run", id: 1, data: { id: 1, runId: "r1", run: { ...RUN, steps: undefined, status: "RUNNING" } } },
      { type: "sse", event: "step", id: 2, data: { id: 2, runId: "r1", step: step("s2", "approve", "WAITING_HUMAN") } },
      {
        type: "sse",
        event: "log",
        id: 3,
        data: { id: 3, runId: "r1", stepId: "s2", nodeId: "approve", at: null, kind: "worker", text: "waiting", tool: null, isError: false },
      },
    );
    expect(state.run?.status).toBe("RUNNING");
    expect(state.run?.steps).toHaveLength(2);
    expect(state.run?.steps.find((s) => s.id === "s2")?.status).toBe("WAITING_HUMAN");
    expect(state.logs.map((l) => l.text)).toEqual(["waiting"]);
    expect(state.lastEventId).toBe(3);
  });

  it("새 회차 단계는 같은 노드의 현재 단계를 바꾸고 지난 단계는 history로 옮긴다(P1 API 3.1)", () => {
    const again = { ...step("s3", "approve", "PENDING"), iteration: 1 };
    const state = apply(
      loaded,
      { type: "sse", event: "step", id: 1, data: { step: step("s2", "approve", "REJECTED") } },
      { type: "sse", event: "step", id: 2, data: { step: again } },
      { type: "sse", event: "step", id: 3, data: { step: { ...again, status: "WAITING_HUMAN" } } },
      { type: "sse", event: "step", id: 4, data: { step: { ...step("s2", "approve", "REJECTED"), decisionNote: "늦게 온 갱신" } } },
    );
    expect(state.run?.steps.map((s) => [s.id, s.status])).toEqual([
      ["s1", "PENDING"],
      ["s3", "WAITING_HUMAN"],
    ]);
    expect(state.run?.history?.map((s) => [s.id, s.decisionNote])).toEqual([["s2", "늦게 온 갱신"]]);
    expect(maxIteration(state.run)).toBe(1);
  });

  it("ignores replayed events after reconnecting", () => {
    const log = (id: number) => ({
      type: "sse" as const,
      event: "log",
      id,
      data: { id, runId: "r1", stepId: null, nodeId: null, at: null, kind: "worker", text: `l${id}` },
    });
    const state = apply(loaded, log(1), log(2), log(2), log(1), log(3));
    expect(state.logs.map((l) => l.id)).toEqual([1, 2, 3]);
  });

  it("ignores summaries for another run and malformed data", () => {
    const state = apply(
      loaded,
      { type: "sse", event: "run", id: 1, data: { run: { id: "other", status: "FAILED" } } },
      { type: "sse", event: "step", id: 2, data: { step: { nope: true } } },
      { type: "sse", event: "log", id: 3, data: "not json" },
    );
    expect(state.run?.status).toBe("QUEUED");
    expect(state.logs).toEqual([]);
    expect(state.lastEventId).toBe(3);
  });

  it("marks the stream ended on end and stays ended", () => {
    const state = apply(
      loaded,
      { type: "stream", status: "open" },
      { type: "sse", event: "end", id: null, data: { runId: "r1", status: "SUCCEEDED" } },
      { type: "stream", status: "reconnecting" },
    );
    expect(state.stream).toBe("ended");
    expect(state.run?.status).toBe("SUCCEEDED");
  });

  it("updates a step after approve/reject", () => {
    const decided = { ...step("s2", "approve", "SUCCEEDED"), decision: "approved" };
    const state = apply(loaded, { type: "step-updated", step: decided });
    expect(state.run?.steps.find((s) => s.id === "s2")?.decision).toBe("approved");
  });

  it("keeps a terminal state when a stale snapshot arrives late (cancel response after SSE end)", () => {
    const stale: RunDetail = {
      ...RUN,
      status: "RUNNING",
      cancelRequested: true,
      steps: [step("s1", "trigger", "RUNNING"), step("s2", "approve", "SKIPPED")],
    };
    const state = apply(
      loaded,
      { type: "sse", event: "step", id: 1, data: { step: step("s1", "trigger", "CANCELLED") } },
      { type: "sse", event: "run", id: 2, data: { run: { id: "r1", status: "CANCELLED", cancelRequested: true } } },
      { type: "sse", event: "end", id: null, data: { runId: "r1", status: "CANCELLED" } },
      { type: "loaded", run: stale },
      { type: "cancel-requested", runId: "r1" },
    );
    expect(state.run?.status).toBe("CANCELLED");
    expect(state.run?.steps.find((s) => s.id === "s1")?.status).toBe("CANCELLED");
    expect(state.run?.cancelRequested).toBe(true);
  });

  it("marks cancel requested without replacing steps", () => {
    const running = apply(loaded, { type: "sse", event: "step", id: 1, data: { step: step("s1", "trigger", "RUNNING") } });
    const state = apply(running, { type: "cancel-requested", runId: "r1" }, { type: "cancel-requested", runId: "other" });
    expect(state.run?.cancelRequested).toBe(true);
    expect(state.run?.steps.find((s) => s.id === "s1")?.status).toBe("RUNNING");
  });

  it("caps the log buffer", () => {
    let state = loaded;
    for (let i = 1; i <= MAX_LOGS + 5; i += 1) {
      state = runViewReducer(state, {
        type: "sse",
        event: "log",
        id: i,
        data: { id: i, runId: "r1", stepId: null, nodeId: null, at: null, kind: "text", text: "x" },
      });
    }
    expect(state.logs).toHaveLength(MAX_LOGS);
    expect(state.logs[0].id).toBe(6);
    expect(state.droppedLogs).toBe(5);
  });
});

describe("helpers", () => {
  it("parses event ids and builds urls", () => {
    expect(parseEventId("12")).toBe(12);
    expect(parseEventId("")).toBeNull();
    expect(parseEventId("1e3")).toBeNull();
    expect(eventsUrl("abc", 0)).toBe("/api/runs/abc/events");
    expect(eventsUrl("abc", 41)).toBe("/api/runs/abc/events?after=41");
  });

  it("backs off up to 30 seconds", () => {
    expect(reconnectDelay(0)).toBe(1000);
    expect(reconnectDelay(1)).toBe(2000);
    expect(reconnectDelay(10)).toBe(30000);
  });
});
