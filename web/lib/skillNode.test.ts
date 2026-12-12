// 스킬 노드(설계 P4 2장·5장): 팔레트 묶음, 줄 모으기, 새 노드 모양으로 바꾸기, 이유 글. 노드 종류는 서버 등록부에서 뽑은 fixture.
import { describe, expect, it } from "vitest";
import nodeTypes from "@/test/nodeTypesP4.json";
import {
  addNode,
  aiNodesFed,
  chainSkillIds,
  convertToNewNodes,
  groupByCategory,
  indexNodeTypes,
  issueText,
  runnerChainOf,
  skillNodeSpec,
  specOf,
  upgradeOf,
} from "@/lib/graph";
import { parseFormSchema } from "@/lib/schema";
import { stageProblem } from "@/lib/skills";
import type { Graph, GraphNode, NodeTypeSpec, Skill } from "@/lib/types";

const types = nodeTypes.nodeTypes as unknown as NodeTypeSpec[];
const index = indexNodeTypes(types);
const A = "a".repeat(32);
const B = "b".repeat(32);

function node(id: string, type: string, typeVersion: number, params: Record<string, unknown> = {}, x = 0): GraphNode {
  return { id, type, typeVersion, params, position: { x, y: 0 } };
}

function edge(a: string, ap: string, b: string, bp: string) {
  return { from: { node: a, port: ap }, to: { node: b, port: bp } };
}

/** P3 모양: 실행기 노드는 있지만 스킬은 AI 작업 노드 속성에. */
function p3Graph(): Graph {
  return {
    nodes: [
      node("trigger", "trigger.manual", 1),
      node("clone", "github.clone", 1, {}, 260),
      node("runner", "runner.select", 1, { runner: "claude", model: "" }, 260),
      node("design", "ai.design", 4, { skills: [A, B], language: "ko" }, 520),
      node("implement", "ai.implement", 2, { skills: [A, B], maxTurns: 40 }, 780),
      node("review", "ai.review", 2, { skills: [], blockOn: "major" }, 1040),
    ],
    edges: [
      edge("trigger", "issue", "clone", "issue"),
      edge("trigger", "issue", "design", "issue"),
      edge("clone", "repo", "design", "repo"),
      edge("runner", "runner", "design", "runner"),
      edge("clone", "repo", "implement", "repo"),
      edge("design", "spec", "implement", "spec"),
      edge("runner", "runner", "implement", "runner"),
      edge("design", "spec", "review", "spec"),
      edge("implement", "change", "review", "change"),
      edge("runner", "runner", "review", "runner"),
    ],
  };
}

const into = (graph: Graph, id: string) => graph.edges.find((e) => e.to.node === id && e.to.port === "runner")?.from.node;

describe("팔레트(설계 P4 2장)", () => {
  it("스킬 묶음은 실행기 바로 아래", () => {
    const groups = groupByCategory(types.filter((t) => t.deprecated !== true));
    expect(groups.map((g) => g.title).slice(0, 3)).toEqual(["실행기", "스킬", "시작"]);
    expect(groups[1].types.map((t) => t.type)).toEqual(["skill.attach"]);
  });

  it("스킬 노드의 id는 skill, skill-2…이고 스킬 칸은 하나만 고르는 칸", () => {
    const spec = skillNodeSpec(index) as NodeTypeSpec;
    const first = addNode({ nodes: [], edges: [] }, index, spec, { x: 0, y: 0 });
    if (!first.ok) throw new Error(first.reason);
    const second = addNode(first.graph, index, spec, { x: 0, y: 0 });
    expect(second.ok && second.nodeId).toBe("skill-2");
    expect(first.nodeId).toBe("skill");
    const field = parseFormSchema(spec.paramsSchema)?.skillFields[0];
    expect(field).toMatchObject({ name: "skills", single: true, stage: null, maxItems: 1 });
  });
});

describe("줄 모으기(서버 skill_chain과 같은 규칙)", () => {
  const chained: Graph = {
    nodes: [
      node("runner", "runner.select", 1, { runner: "claude", model: "" }),
      node("skill", "skill.attach", 1, { skills: [A] }),
      node("skill-2", "skill.attach", 1, { skills: [B] }),
      node("skill-3", "skill.attach", 1, { skills: [A] }),
      node("design", "ai.design", 5),
      node("implement", "ai.implement", 3),
    ],
    edges: [
      edge("runner", "runner", "skill", "runner"),
      edge("skill", "runner", "skill-2", "runner"),
      edge("skill-2", "runner", "skill-3", "runner"),
      edge("skill-3", "runner", "design", "runner"),
      edge("skill", "runner", "implement", "runner"),
    ],
  };

  it("실행기 쪽부터, 같은 스킬은 한 번", () => {
    const chain = runnerChainOf(chained, index, "design");
    expect(chain.skills.map((s) => [s.skillId, s.nodeId, s.edgeIndex])).toEqual([
      [A, "skill", 1],
      [B, "skill-2", 2],
      [A, "skill-3", 3],
    ]);
    expect(chain.runnerNodeId).toBe("runner");
    expect(chainSkillIds(chain)).toEqual([A, B]);
    expect(chainSkillIds(runnerChainOf(chained, index, "implement"))).toEqual([A]);
  });

  it("스킬 노드에서 줄을 따라 닿는 AI 작업 노드", () => {
    expect(aiNodesFed(chained, index, "skill").map((n) => n.id)).toEqual(["implement", "design"]);
    expect(aiNodesFed(chained, index, "skill-3").map((n) => n.id)).toEqual(["design"]);
  });
});

describe("새 노드 모양으로 바꾸기(설계 P4 5장)", () => {
  it("스킬을 속성에서 고르는 버전도 바꿀 대상이고, 새 버전은 아니다", () => {
    expect(upgradeOf(index, node("d", "ai.design", 4))?.typeVersion).toBe(5);
    expect(upgradeOf(index, node("d", "ai.design", 3))?.typeVersion).toBe(5);
    expect(upgradeOf(index, node("i", "ai.implement", 2))?.typeVersion).toBe(3);
    expect(upgradeOf(index, node("r", "ai.review", 1))?.typeVersion).toBe(3);
    expect(upgradeOf(index, node("d", "ai.design", 5))).toBeUndefined();
    expect(upgradeOf(index, node("s", "skill.attach", 1))).toBeUndefined();
  });

  it("속성의 스킬을 같은 순서의 스킬 노드 줄로, 같은 실행기·같은 스킬이면 줄을 같이 쓴다", () => {
    const result = convertToNewNodes(p3Graph(), index);
    if (!result.ok) throw new Error(result.reason);
    expect([result.converted, result.added, result.skillNodes]).toEqual([3, 0, 2]);
    const g = result.graph;
    const byId = new Map(g.nodes.map((n) => [n.id, n]));
    expect(byId.get("skill")?.params).toEqual({ skills: [A] });
    expect(byId.get("skill-2")?.params).toEqual({ skills: [B] });
    expect(into(g, "skill")).toBe("runner");
    expect(into(g, "skill-2")).toBe("skill");
    expect(into(g, "design")).toBe("skill-2");
    expect(into(g, "implement")).toBe("skill-2");
    expect(into(g, "review")).toBe("runner"); // 스킬이 없으면 실행기에 그대로
    expect(byId.get("design")).toMatchObject({ typeVersion: 5, params: { language: "ko" } });
    expect(byId.get("implement")).toMatchObject({ typeVersion: 3, params: { maxTurns: 40 } });
    expect(byId.get("review")).toMatchObject({ typeVersion: 3, params: { blockOn: "major" } });
    // 입력 하나에 연결 하나: 옛 연결은 지웠다
    expect(g.edges.filter((e) => e.to.port === "runner" && ["design", "implement", "review"].includes(e.to.node))).toHaveLength(3);
    expect(chainSkillIds(runnerChainOf(g, index, "design"))).toEqual([A, B]);
    expect(convertToNewNodes(g, index)).toEqual({ ok: false, reason: "바꿀 옛 AI 작업 노드가 없습니다" });
  });

  it("P3 전 모양(속성에 실행기와 스킬)은 실행기 노드와 스킬 노드를 함께 만든다", () => {
    const graph: Graph = {
      nodes: [node("design", "ai.design", 3, { runner: "codex", model: "m1", skills: [B], language: "en" }, 520)],
      edges: [],
    };
    const result = convertToNewNodes(graph, index);
    if (!result.ok) throw new Error(result.reason);
    expect([result.added, result.skillNodes]).toEqual([1, 1]);
    const g = result.graph;
    expect(g.nodes.find((n) => n.id === "runner")?.params).toEqual({ runner: "codex", model: "m1" });
    expect(into(g, "skill")).toBe("runner");
    expect(into(g, "design")).toBe("skill");
    expect(g.nodes.find((n) => n.id === "design")?.params).toEqual({ language: "en" });
    expect(specOf(index, g.nodes.find((n) => n.id === "design") as GraphNode)?.skillsFromRunner).toBe(true);
  });
});

describe("쓸 수 없는 스킬의 이유", () => {
  it("검증 이슈 글에 이유를 덧붙인다", () => {
    const issue = { code: "SKILL_UNAVAILABLE", message: "이 단계에 쓸 수 없는 스킬입니다", nodeId: "design", edgeIndex: 1, port: null, field: null };
    expect(issueText({ ...issue, reason: "STAGE" })).toBe("이 단계에 쓸 수 없는 스킬입니다 — 이 단계에 쓰는 스킬이 아닙니다");
    expect(issueText({ ...issue, reason: null })).toBe("이 단계에 쓸 수 없는 스킬입니다");
    expect(issueText(issue)).toBe("이 단계에 쓸 수 없는 스킬입니다");
  });

  it("스킬 노드 칸의 단계 확인은 서버와 같은 순서", () => {
    const skill = {
      id: A,
      name: "ext",
      enabled: true,
      builtin: false,
      sourceKind: "GITHUB",
      stages: ["design", "implement"],
      trustedStages: [],
    } as unknown as Skill;
    expect(stageProblem(skill, "design")).toBeNull();
    expect(stageProblem(skill, "implement")).toBe("UNTRUSTED");
    expect(stageProblem(skill, "review")).toBe("STAGE");
    expect(stageProblem({ ...skill, enabled: false }, "design")).toBe("DISABLED");
    expect(stageProblem(undefined, "design")).toBe("MISSING");
  });
});
