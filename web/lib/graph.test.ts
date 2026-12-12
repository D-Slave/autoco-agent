import { describe, expect, it } from "vitest";
import {
  addNode,
  checkConnection,
  edgeKey,
  exampleGraph,
  groupByCategory,
  indexNodeTypes,
  inHandle,
  nextNodeId,
  outHandle,
  removeNode,
} from "@/lib/graph";
import type { Graph, NodeTypeSpec, PortSpec, PortTypeInfo } from "@/lib/types";

const PORT_TYPES: PortTypeInfo[] = [
  { type: "issue", title: "이슈" },
  { type: "repo", title: "레포" },
  { type: "spec", title: "설계" },
  { type: "approval", title: "승인" },
  { type: "pr", title: "PR" },
  { type: "runner", title: "실행기" },
];

function port(name: string, type: string): PortSpec {
  return { name, type, title: name, required: true };
}

function spec(type: string, category: string, inputs: PortSpec[], outputs: PortSpec[], extra: Partial<NodeTypeSpec> = {}): NodeTypeSpec {
  return {
    type,
    typeVersion: 1,
    title: type,
    description: "",
    category,
    inputs,
    outputs,
    permissions: [],
    timeoutSeconds: 60,
    retrySafe: true,
    trigger: false,
    human: false,
    paramsSchema: { type: "object", properties: {}, required: [] },
    runInputsSchema: null,
    ...extra,
  };
}

const TYPES = [
  spec("trigger.manual", "trigger", [], [port("issue", "issue")], {
    trigger: true,
    paramsSchema: { type: "object", properties: { defaultRepo: { type: "string", default: "" } }, required: [] },
  }),
  spec("github.clone", "github", [port("issue", "issue")], [port("repo", "repo")]),
  spec("runner.select", "runner", [], [port("runner", "runner")], { source: true }),
  spec("ai.design", "ai", [port("issue", "issue"), port("repo", "repo"), port("runner", "runner")], [port("spec", "spec")], {
    typeVersion: 5,
    skillsFromRunner: true,
  }),
  spec("human.approval", "human", [port("spec", "spec")], [port("approval", "approval")], { human: true }),
  spec("github.pr", "github", [port("repo", "repo"), port("spec", "spec"), port("approval", "approval")], [port("pr", "pr")], {
    typeVersion: 2,
  }),
];
const INDEX = indexNodeTypes(TYPES);

function graphOf(...nodes: [string, string][]): Graph {
  return {
    nodes: nodes.map(([id, type]) => ({
      id,
      type,
      typeVersion: TYPES.find((t) => t.type === type)?.typeVersion ?? 1,
      params: {},
      position: { x: 0, y: 0 },
    })),
    edges: [],
  };
}

const connect = (graph: Graph, source: string, from: string, target: string, to: string) =>
  checkConnection(graph, INDEX, PORT_TYPES, {
    source,
    sourceHandle: outHandle(from),
    target,
    targetHandle: inHandle(to),
  });

describe("checkConnection", () => {
  const graph = graphOf(["trigger", "trigger.manual"], ["clone", "github.clone"], ["design", "ai.design"]);

  it("allows output → input of the same port type", () => {
    const result = connect(graph, "trigger", "issue", "clone", "issue");
    expect(result).toEqual({ ok: true, edge: { from: { node: "trigger", port: "issue" }, to: { node: "clone", port: "issue" } } });
  });

  it("rejects different port types with a reason naming both types", () => {
    const result = connect(graph, "trigger", "issue", "design", "repo");
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.reason).toBe("포트 타입이 다릅니다: 이슈 → 레포");
  });

  it("rejects a second connection into the same input", () => {
    const withEdge: Graph = {
      ...graph,
      edges: [{ from: { node: "trigger", port: "issue" }, to: { node: "design", port: "issue" } }],
    };
    const result = connect(withEdge, "trigger", "issue", "design", "issue");
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.reason).toContain("이미 연결");
  });

  it("rejects self loops, unknown ports and wrong direction", () => {
    expect(connect(graph, "design", "spec", "design", "issue").ok).toBe(false);
    expect(connect(graph, "trigger", "nope", "clone", "issue").ok).toBe(false);
    const reversed = checkConnection(graph, INDEX, PORT_TYPES, {
      source: "clone",
      sourceHandle: inHandle("issue"),
      target: "trigger",
      targetHandle: outHandle("issue"),
    });
    expect(reversed.ok).toBe(false);
  });

  it("rejects nodes of unknown types", () => {
    const g = graphOf(["a", "unknown.type"], ["clone", "github.clone"]);
    expect(connect(g, "a", "issue", "clone", "issue").ok).toBe(false);
  });
});

describe("graph edits", () => {
  it("adds nodes with schema defaults and unique ids", () => {
    const first = addNode({ nodes: [], edges: [] }, INDEX, TYPES[0], { x: 10.4, y: 20.6 });
    expect(first.ok).toBe(true);
    if (!first.ok) return;
    expect(first.graph.nodes[0]).toEqual({
      id: "manual",
      type: "trigger.manual",
      typeVersion: 1,
      params: { defaultRepo: "" },
      position: { x: 10, y: 21 },
    });
    expect(nextNodeId(exampleGraph(), "ai.design")).toBe("design-2");
  });

  it("allows only one trigger", () => {
    const result = addNode(exampleGraph(), INDEX, TYPES[0], { x: 0, y: 0 });
    expect(result.ok).toBe(false);
  });

  it("removes a node with its edges", () => {
    const graph = removeNode(exampleGraph(), "design");
    expect(graph.nodes.map((n) => n.id)).not.toContain("design");
    expect(graph.edges.every((e) => e.from.node !== "design" && e.to.node !== "design")).toBe(true);
    expect(graph.edges.map(edgeKey)).toContain("trigger:issue->clone:issue");
  });

  it("groups the palette by category in contract order", () => {
    expect(groupByCategory(TYPES).map((g) => g.category)).toEqual(["runner", "trigger", "github", "ai", "human"]);
  });

  it("example graph only connects matching port types", () => {
    const graph = exampleGraph();
    for (const edge of graph.edges) {
      const without: Graph = { ...graph, edges: graph.edges.filter((e) => e !== edge) };
      expect(connect(without, edge.from.node, edge.from.port, edge.to.node, edge.to.port).ok).toBe(true);
    }
  });

  it("example graph uses the same node versions as the server seed (runner node, design v5, PR v2)", () => {
    const versions = Object.fromEntries(exampleGraph().nodes.map((n) => [n.type, n.typeVersion]));
    expect(versions).toEqual({
      "trigger.manual": 1,
      "github.clone": 1,
      "runner.select": 1,
      "ai.design": 5,
      "human.approval": 1,
      "github.pr": 2,
    });
  });
});
