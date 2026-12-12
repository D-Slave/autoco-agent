// 실행기(설계 P3): 팔레트 묶음, 옛 흐름 바꾸기, 모델 칸, 실행기 상태. 노드 종류는 서버 등록부에서 뽑은 fixture.
import { describe, expect, it } from "vitest";
import nodeTypes from "@/test/nodeTypesP3.json";
import { convertToRunnerNodes, groupByCategory, indexNodeTypes, runnerNodeSpec, runnerUpgradeOf, specOf } from "@/lib/graph";
import { noRunnerReady, runnerState, runnerSummary, runnerUsageLabel, toolReady } from "@/lib/runners";
import { modelsFor, parseFormSchema, widgetOf, withFieldValue } from "@/lib/schema";
import type { Graph, GraphNode, NodeTypeSpec, ToolInfo } from "@/lib/types";

const types = nodeTypes.nodeTypes as unknown as NodeTypeSpec[];
const index = indexNodeTypes(types);

function node(id: string, type: string, typeVersion: number, params: Record<string, unknown> = {}, x = 0): GraphNode {
  return { id, type, typeVersion, params, position: { x, y: 0 } };
}

function edge(a: string, ap: string, b: string, bp: string) {
  return { from: { node: a, port: ap }, to: { node: b, port: bp } };
}

/** 옛 모양(P2): 실행기·모델이 AI 작업 노드 속성에 있다. */
function oldGraph(): Graph {
  return {
    nodes: [
      node("trigger", "trigger.manual", 1),
      node("clone", "github.clone", 1, {}, 260),
      node("design", "ai.design", 3, { runner: "claude", model: "opus", skills: ["a".repeat(32)], language: "en" }, 520),
      node("implement", "ai.implement", 1, { runner: "claude", model: "opus", maxTurns: 40 }, 780),
      node("review", "ai.review", 1, { runner: "codex", blockOn: "major" }, 1040),
    ],
    edges: [
      edge("trigger", "issue", "clone", "issue"),
      edge("trigger", "issue", "design", "issue"),
      edge("clone", "repo", "design", "repo"),
      edge("clone", "repo", "implement", "repo"),
      edge("design", "spec", "implement", "spec"),
      edge("design", "spec", "review", "spec"),
      edge("implement", "change", "review", "change"),
    ],
  };
}

describe("팔레트 묶음(설계 P3 6장)", () => {
  it("실행기가 맨 위, AI 분류는 'AI 작업'", () => {
    const groups = groupByCategory(types.filter((t) => t.deprecated !== true));
    expect(groups.map((g) => g.title)).toEqual(["실행기", "시작", "GitHub", "AI 작업", "사람"]);
    expect(groups[0].types.map((t) => t.type)).toEqual(["runner.select"]);
  });
});

describe("실행기 노드로 바꾸기(설계 P3 5장)", () => {
  it("옛 AI 작업 노드만 바꿀 대상이고, 새 버전은 아니다", () => {
    expect(runnerNodeSpec(index)?.type).toBe("runner.select");
    expect(runnerUpgradeOf(index, node("d", "ai.design", 3))?.typeVersion).toBe(4);
    expect(runnerUpgradeOf(index, node("d", "ai.design", 1))?.typeVersion).toBe(4);
    expect(runnerUpgradeOf(index, node("d", "ai.design", 4))).toBeUndefined();
    expect(runnerUpgradeOf(index, node("c", "github.clone", 1))).toBeUndefined();
  });

  it("실행기·모델 조합마다 실행기 노드 하나, 같은 조합은 같이 쓰고 노드를 새 버전으로", () => {
    const result = convertToRunnerNodes(oldGraph(), index);
    if (!result.ok) throw new Error(result.reason);
    expect([result.converted, result.added]).toEqual([3, 2]);
    const byId = new Map(result.graph.nodes.map((n) => [n.id, n]));
    expect(byId.get("runner")?.params).toEqual({ runner: "claude", model: "opus" });
    expect(byId.get("runner-2")?.params).toEqual({ runner: "codex", model: "" });
    expect(byId.get("design")).toMatchObject({ typeVersion: 4, params: { skills: ["a".repeat(32)], language: "en" } });
    expect(byId.get("implement")).toMatchObject({ typeVersion: 2, params: { maxTurns: 40 } });
    expect(byId.get("review")).toMatchObject({ typeVersion: 2, params: { blockOn: "major" } });
    for (const id of ["design", "implement", "review"]) expect(byId.get(id)?.params).not.toHaveProperty("runner");
    const runnerEdges = result.graph.edges.filter((e) => e.to.port === "runner").map((e) => `${e.from.node}->${e.to.node}`);
    expect(runnerEdges).toEqual(["runner->design", "runner->implement", "runner-2->review"]);
    // 옛 연결은 그대로 남는다
    expect(result.graph.edges.length).toBe(oldGraph().edges.length + 3);
    // 모든 노드가 새 버전 종류다
    for (const n of result.graph.nodes) expect(specOf(index, n)?.deprecated).not.toBe(true);
  });

  it("같은 조합의 실행기 노드가 이미 있으면 그것을 쓴다", () => {
    const graph = oldGraph();
    graph.nodes.push(node("mine", "runner.select", 1, { runner: "codex", model: "" }));
    const result = convertToRunnerNodes(graph, index);
    if (!result.ok) throw new Error(result.reason);
    expect(result.added).toBe(1);
    expect(result.graph.edges.find((e) => e.to.node === "review" && e.to.port === "runner")?.from.node).toBe("mine");
  });

  it("바꿀 노드가 없으면 알린다", () => {
    const converted = convertToRunnerNodes(oldGraph(), index);
    if (!converted.ok) throw new Error(converted.reason);
    expect(convertToRunnerNodes(converted.graph, index)).toEqual({ ok: false, reason: "바꿀 옛 AI 작업 노드가 없습니다" });
  });
});

describe("모델 칸(runner-model)", () => {
  const parsed = parseFormSchema(specOf(index, { type: "runner.select", typeVersion: 1 })?.paramsSchema);
  const schema = parsed!.schema;

  it("고른 실행기의 알려진 모델을 보인다", () => {
    expect(widgetOf(schema.properties.model)).toBe("runner-model");
    expect(modelsFor(schema.properties.model, { runner: "claude" }).map((m) => m.id)).toEqual(["opus", "sonnet", "haiku"]);
    expect(modelsFor(schema.properties.model, { runner: "codex" })).toEqual([]);
  });

  it("실행기를 바꾸면 모델을 비운다(맞지 않는 조합을 만들지 않는다)", () => {
    expect(withFieldValue(schema, { runner: "claude", model: "opus" }, "runner", "codex")).toEqual({ runner: "codex", model: "" });
    expect(withFieldValue(schema, { runner: "claude", model: "opus" }, "runner", "claude")).toEqual({ runner: "claude", model: "opus" });
    expect(withFieldValue(schema, { runner: "claude", model: "" }, "model", "sonnet")).toEqual({ runner: "claude", model: "sonnet" });
  });
});

describe("실행기 상태", () => {
  const claude: ToolInfo = { name: "claude", required: false, runner: true, installed: true, version: "2", loggedIn: true, outdated: false, hint: null };
  const codex: ToolInfo = { ...claude, name: "codex", installed: false, loggedIn: null, outdated: null };

  it("하나라도 준비되면 된다", () => {
    expect(toolReady(claude)).toBe(true);
    expect(noRunnerReady([claude, codex])).toBe(false);
    expect(noRunnerReady([{ ...claude, loggedIn: false }, codex])).toBe(true);
    expect(noRunnerReady([{ ...claude, runner: undefined }])).toBe(false); // 옛 서버
  });

  it("노드 그림의 상태와 글", () => {
    expect(runnerState([claude, codex], "claude")).toBe("ok");
    expect(runnerState([claude, codex], "codex")).toBe("missing");
    expect(runnerState([{ ...claude, loggedIn: false }], "claude")).toBe("login");
    expect(runnerState([{ ...claude, outdated: true }], "claude")).toBe("outdated");
    expect(runnerState(undefined, "claude")).toBeNull();
    const spec = specOf(index, { type: "runner.select", typeVersion: 1 })!;
    expect(runnerSummary(spec, node("r", "runner.select", 1, { runner: "claude", model: "sonnet" }))).toEqual({
      runner: "claude",
      title: "Claude",
      model: "Sonnet(최신)",
    });
    expect(runnerSummary(spec, node("r", "runner.select", 1, { runner: "codex", model: "" }))?.model).toBe("CLI 기본 모델");
    expect(runnerSummary(specOf(index, { type: "ai.design", typeVersion: 4 })!, node("d", "ai.design", 4))).toBeNull();
  });
});

describe("사용량의 실행기·모델 이름", () => {
  it("실행기 이름, 모델이 없으면 CLI 기본, 실행기가 없으면 P3 전 단계", () => {
    expect(runnerUsageLabel("claude", "sonnet")).toEqual({ runner: "Claude", model: "sonnet" });
    expect(runnerUsageLabel("codex", null)).toEqual({ runner: "Codex", model: "CLI 기본 모델" });
    expect(runnerUsageLabel("agy", null).runner).toBe("agy");
    expect(runnerUsageLabel(null, null)).toEqual({ runner: "기록 없음", model: "P3 전 단계" });
  });
});
