// AI 작업 노드 속성에서 스킬 붙이기·빼기: 그 노드의 실행기 입력 앞에만 스킬 노드를 끼우고, 빼면 앞뒤를 다시 잇는다.
import { describe, expect, it } from "vitest";
import nodeTypes from "@/test/nodeTypesP4.json";
import { aiNodesFed, attachSkill, chainSkillIds, detachSkill, indexNodeTypes, runnerChainOf } from "@/lib/graph";
import type { Graph, GraphNode, NodeTypeSpec } from "@/lib/types";

const index = indexNodeTypes(nodeTypes.nodeTypes as unknown as NodeTypeSpec[]);
const A = "a".repeat(32);
const B = "b".repeat(32);

function node(id: string, type: string, typeVersion: number, params: Record<string, unknown> = {}, x = 0, y = 0): GraphNode {
  return { id, type, typeVersion, params, position: { x, y } };
}

function edge(a: string, ap: string, b: string, bp: string) {
  return { from: { node: a, port: ap }, to: { node: b, port: bp } };
}

/** 실행기 하나를 설계·구현이 같이 쓰는 새 모양 흐름. */
function graph(): Graph {
  return {
    nodes: [
      node("runner", "runner.select", 1, { runner: "claude", model: "" }, 0, 200),
      node("design", "ai.design", 5, { language: "ko" }, 400, 0),
      node("implement", "ai.implement", 3, {}, 800, 0),
    ],
    edges: [edge("runner", "runner", "design", "runner"), edge("runner", "runner", "implement", "runner"), edge("design", "spec", "implement", "spec")],
  };
}

function must<T extends { ok: boolean }>(result: T): Extract<T, { ok: true }> {
  if (!result.ok) throw new Error((result as unknown as { reason: string }).reason);
  return result as Extract<T, { ok: true }>;
}

describe("attachSkill", () => {
  it("고른 노드의 실행기 입력 앞에만 스킬 노드를 끼운다", () => {
    const { graph: next } = must(attachSkill(graph(), index, "design", A));
    const skill = next.nodes.find((n) => n.type === "skill.attach");
    expect(skill).toMatchObject({ id: "skill", params: { skills: [A] }, position: { x: 200, y: 380 } }); // 가운데(200,220)는 실행기와 겹쳐 한 칸 아래
    expect(chainSkillIds(runnerChainOf(next, index, "design"))).toEqual([A]);
    expect(chainSkillIds(runnerChainOf(next, index, "implement"))).toEqual([]);
    expect(runnerChainOf(next, index, "design").runnerNodeId).toBe("runner");
    expect(next.edges).toHaveLength(4);
  });

  it("두 번째 스킬은 줄 끝(노드 바로 앞)에 붙고 순서가 남는다", () => {
    const once = must(attachSkill(graph(), index, "design", A)).graph;
    const twice = must(attachSkill(once, index, "design", B)).graph;
    expect(chainSkillIds(runnerChainOf(twice, index, "design"))).toEqual([A, B]);
  });

  it("이미 붙은 스킬, 실행기 입력이 없는 노드, AI 작업 노드가 아닌 노드는 거절", () => {
    const once = must(attachSkill(graph(), index, "design", A)).graph;
    expect(attachSkill(once, index, "design", A)).toEqual({ ok: false, reason: "이미 붙은 스킬입니다" });
    const loose = { ...graph(), edges: [] };
    expect(attachSkill(loose, index, "design", A)).toEqual({ ok: false, reason: "실행기 입력을 먼저 이으세요" });
    expect(attachSkill(graph(), index, "runner", A).ok).toBe(false);
  });
});

describe("detachSkill", () => {
  it("스킬 노드를 지우고 앞뒤를 다시 잇는다", () => {
    const twice = must(attachSkill(must(attachSkill(graph(), index, "design", A)).graph, index, "design", B)).graph;
    const first = runnerChainOf(twice, index, "design").skills[0].nodeId;
    const { graph: next } = must(detachSkill(twice, index, "design", first));
    expect(chainSkillIds(runnerChainOf(next, index, "design"))).toEqual([B]);
    expect(runnerChainOf(next, index, "design").runnerNodeId).toBe("runner");
    const last = must(detachSkill(next, index, "design", runnerChainOf(next, index, "design").skills[0].nodeId)).graph;
    expect(last.edges).toEqual(expect.arrayContaining(graph().edges));
    expect(last.nodes.map((n) => n.id).sort()).toEqual(["design", "implement", "runner"]);
  });

  it("다른 AI 작업 노드에도 스킬을 대는 스킬 노드는 빼지 않는다", () => {
    const shared: Graph = {
      nodes: [...graph().nodes, node("skill", "skill.attach", 1, { skills: [A] })],
      edges: [
        edge("runner", "runner", "skill", "runner"),
        edge("skill", "runner", "design", "runner"),
        edge("skill", "runner", "implement", "runner"),
        edge("design", "spec", "implement", "spec"),
      ],
    };
    expect(aiNodesFed(shared, index, "skill")).toHaveLength(2);
    const result = detachSkill(shared, index, "design", "skill");
    expect(result.ok).toBe(false);
    expect(!result.ok && result.reason).toContain("implement");
  });
});
