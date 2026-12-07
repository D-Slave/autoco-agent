// P1 화면 규칙: 되돌림 연결 그리기, 갈래 글, 글 목록 칸, 외부 스킬 신뢰, 승인 대상(P1 설계 10장·11장 web).

import { describe, expect, it } from "vitest";
import nodeTypes from "@/test/nodeTypesP1.json";
import { approvalSubjects, rejectLoopsBack } from "@/components/RunDetailView";
import { edgeLabel } from "@/components/FlowCanvas";
import { checkConnection, edgeKey, indexNodeTypes, inHandle, LOOP_DEFAULT, outHandle, setLoopMax, specOf } from "@/lib/graph";
import { parseFormSchema, stringListFrom } from "@/lib/schema";
import { needsTrust, usable } from "@/lib/skills";
import { makeSkill } from "@/test/fixtures";
import type { Graph, GraphNode, NodeTypesResponse, RunDetail, Step } from "@/lib/types";

const RESPONSE = nodeTypes as unknown as NodeTypesResponse;
const INDEX = indexNodeTypes(RESPONSE.nodeTypes);

function node(id: string, type: string, typeVersion = 1): GraphNode {
  return { id, type, typeVersion, params: {}, position: { x: 0, y: 0 } };
}

function codeGraph(): Graph {
  return {
    nodes: [node("impl", "ai.implement"), node("check", "check.run"), node("review", "ai.review")],
    edges: [
      { from: { node: "impl", port: "change" }, to: { node: "check", port: "change" } },
      { from: { node: "check", port: "passed" }, to: { node: "review", port: "change" } },
    ],
  };
}

function connect(graph: Graph, source: string, sourcePort: string, target: string, targetPort: string) {
  return checkConnection(graph, INDEX, RESPONSE.portTypes, {
    source,
    sourceHandle: outHandle(sourcePort),
    target,
    targetHandle: inHandle(targetPort),
  });
}

describe("되돌림 연결", () => {
  it("지적(feedback) 출력을 되돌림 입력으로 이으면 상한 기본값의 되돌림 연결이 된다", () => {
    const result = connect(codeGraph(), "review", "changes", "impl", "feedback");
    expect(result).toEqual({
      ok: true,
      edge: { from: { node: "review", port: "changes" }, to: { node: "impl", port: "feedback" }, loop: { maxIterations: LOOP_DEFAULT } },
    });
  });

  it("보통 입력으로 이으면 되돌림이 아니다", () => {
    const result = connect(codeGraph(), "review", "approved", "check", "change");
    // check.change에는 이미 연결이 있다
    expect(result.ok).toBe(false);
    const fresh = connect({ ...codeGraph(), edges: [] }, "impl", "change", "check", "change");
    expect(fresh.ok && fresh.edge.loop).toBeUndefined();
  });

  it("되돌림은 흐름 하나에 4개까지", () => {
    const graph = codeGraph();
    const loops = ["a", "b", "c", "d"].map((id) => ({
      from: { node: "review", port: "changes" },
      to: { node: id, port: "feedback" },
      loop: { maxIterations: 1 },
    }));
    const result = connect({ ...graph, edges: [...graph.edges, ...loops] }, "check", "failed", "impl", "feedback");
    expect(result).toEqual({ ok: false, reason: "되돌림 연결은 흐름 하나에 4개까지입니다" });
  });

  it("상한은 1~5로 맞추고 되돌림이 아닌 연결은 건드리지 않는다", () => {
    const loop = { from: { node: "review", port: "changes" }, to: { node: "impl", port: "feedback" }, loop: { maxIterations: 2 } };
    const graph = { ...codeGraph(), edges: [...codeGraph().edges, loop] };
    expect(setLoopMax(graph, edgeKey(loop), 9).edges[2].loop).toEqual({ maxIterations: 5 });
    expect(setLoopMax(graph, edgeKey(loop), 0).edges[2].loop).toEqual({ maxIterations: 1 });
    expect(setLoopMax(graph, edgeKey(graph.edges[0]), 3).edges[0]).toEqual(graph.edges[0]);
  });

  it("연결 글: 갈래 이름과 되돌림 상한(실행 상세는 쓴 횟수)", () => {
    const graph = codeGraph();
    const loop = { from: { node: "check", port: "failed" }, to: { node: "impl", port: "feedback" }, loop: { maxIterations: 2 } };
    expect(edgeLabel(graph.edges[0], graph, INDEX)).toBe("");
    expect(edgeLabel(graph.edges[1], graph, INDEX)).toBe("통과");
    expect(edgeLabel(loop, graph, INDEX)).toBe("실패 ↺ 최대 2");
    expect(edgeLabel(loop, graph, INDEX, { edge: 2, used: 1, max: 2 })).toBe("실패 ↺ 1/2");
  });
});

describe("속성 칸", () => {
  it("CI 기다리기의 무시할 검사는 글 목록 칸", () => {
    const spec = specOf(INDEX, { type: "github.wait_ci", typeVersion: 1 });
    const parsed = parseFormSchema(spec?.paramsSchema);
    expect(parsed?.unsupported).toEqual([]);
    expect(parsed?.listFields).toEqual([
      { name: "ignore", title: "무시할 검사", description: "이 이름의 검사는 보지 않는다", maxItems: 50, itemMaxLength: 200 },
    ]);
    expect(Object.keys(parsed?.schema.properties ?? {})).toEqual(["pollSeconds", "timeoutMinutes"]);
    expect(stringListFrom(["build", 3, "lint"])).toEqual(["build", "lint"]);
    expect(stringListFrom("build")).toEqual([]);
  });

  it("리뷰·구현 노드의 스킬 칸 단계", () => {
    const review = parseFormSchema(specOf(INDEX, { type: "ai.review", typeVersion: 1 })?.paramsSchema);
    const implement = parseFormSchema(specOf(INDEX, { type: "ai.implement", typeVersion: 1 })?.paramsSchema);
    expect(review?.skillFields.map((f) => f.stage)).toEqual(["review"]);
    expect(implement?.skillFields.map((f) => f.stage)).toEqual(["implement"]);
  });
});

describe("외부 스킬 신뢰", () => {
  const github = makeSkill({ sourceKind: "GITHUB", stages: ["implement", "review"] });

  it("구현 단계는 신뢰를 켠 외부 스킬만 고를 수 있다", () => {
    expect(needsTrust(github, "implement")).toBe(true);
    expect(usable(github, "implement")).toBe(false);
    expect(usable({ ...github, trustedStages: ["implement"] }, "implement")).toBe(true);
  });

  it("리뷰 단계와 직접 올린 스킬은 신뢰가 필요 없다", () => {
    expect(usable(github, "review")).toBe(true);
    expect(usable(makeSkill({ stages: ["implement"] }), "implement")).toBe(true);
  });
});

function step(nodeId: string, outputs: Record<string, unknown> | null): Step {
  return {
    id: `s-${nodeId}`,
    nodeId,
    nodeType: "x",
    typeVersion: 1,
    status: "SUCCEEDED",
    attempt: 1,
    errorCode: null,
    errorMessage: null,
    outputs,
    usage: null,
    waitMessage: null,
    decision: null,
    decisionNote: null,
    startedAt: null,
    finishedAt: null,
  };
}

describe("승인 대상", () => {
  const graph: Graph = {
    nodes: [node("design", "ai.design", 3), node("ask", "human.approval", 2)],
    edges: [
      { from: { node: "design", port: "spec" }, to: { node: "ask", port: "spec" } },
      { from: { node: "ask", port: "rejected" }, to: { node: "design", port: "feedback" }, loop: { maxIterations: 2 } },
    ],
  };

  it("승인 단계 입력에 이어진 앞 단계 출력을 보인다", () => {
    const run = { graph, steps: [step("design", { spec: { title: "설계" } }), step("ask", null)] } as Pick<RunDetail, "graph" | "steps">;
    const subjects = approvalSubjects(run, run.steps[1]);
    expect(subjects.map((s) => [s.port, s.fromPort, s.value])).toEqual([["spec", "spec", { title: "설계" }]]);
  });

  it("반려 출력이 이어져 있으면 반려해도 되돌아간다", () => {
    expect(rejectLoopsBack(graph, "ask")).toBe(true);
    expect(rejectLoopsBack({ ...graph, edges: [graph.edges[0]] }, "ask")).toBe(false);
  });
});
