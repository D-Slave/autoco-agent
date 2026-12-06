"use client";

import { useApi } from "@/components/SessionProvider";
import { EXAMPLE_FLOW_NAME, type NodeTypeIndex } from "@/lib/graph";
import { useLoad } from "@/lib/hooks";
import { parseFormSchema, pickFields, type ParsedSchema } from "@/lib/schema";
import { designNodeOf } from "@/lib/skills";
import type { DesignSettings, Flow, FlowSummary, GraphNode, NodeTypeSpec } from "@/lib/types";

/** 설계 흐름: `trigger.manual`·`ai.design`을 하나씩 가진 흐름. */
export interface DesignFlow {
  id: string;
  name: string;
  version: number;
  valid: boolean;
  designNode: GraphNode;
}

// 한 화면에서 흐름 그래프를 받아 보는 상한(로컬 앱이라 흐름이 많지 않다)
const MAX_FLOWS = 100;

export function useDesignFlows() {
  const api = useApi();
  return useLoad<DesignFlow[]>("design-flows", async () => {
    const { flows } = await api.get<{ flows: FlowSummary[] }>("/api/flows");
    const full = await Promise.all(
      flows.slice(0, MAX_FLOWS).map((f) => api.get<Flow>(`/api/flows/${encodeURIComponent(f.id)}`).catch(() => null)),
    );
    const out: DesignFlow[] = [];
    for (const flow of full) {
      if (!flow) continue;
      const designNode = designNodeOf(flow.graph.nodes);
      if (designNode) out.push({ id: flow.id, name: flow.name, version: flow.version, valid: flow.validation.valid, designNode });
    }
    return out;
  });
}

export function useDesignSettings() {
  const api = useApi();
  return useLoad<DesignSettings>("design-settings", () => api.get<DesignSettings>("/api/design/settings"));
}

/** 기본값의 흐름이 있으면 그것, 없으면 예제 흐름, 그것도 없으면 첫 번째. */
export function defaultFlowId(flows: DesignFlow[], preferred: string | null): string | null {
  if (preferred && flows.some((f) => f.id === preferred)) return preferred;
  return (flows.find((f) => f.name === EXAMPLE_FLOW_NAME) ?? flows[0])?.id ?? null;
}

/** 새로 쓰는(옛 버전이 아닌) 노드 종류 중 가장 높은 버전. */
export function currentSpec(index: NodeTypeIndex, type: string): NodeTypeSpec | null {
  let best: NodeTypeSpec | null = null;
  for (const spec of index.values()) {
    if (spec.type !== type || spec.deprecated === true) continue;
    if (!best || spec.typeVersion > best.typeVersion) best = spec;
  }
  return best;
}

export const DESIGN_FIELDS = ["runner", "model", "language", "extraInstructions"] as const;

/** `ai.design` 속성 중 설계 화면이 그리는 칸(실행기·모델·문서 언어·추가 지시). */
export function designSchema(index: NodeTypeIndex, fields: readonly string[] = DESIGN_FIELDS): ParsedSchema | null {
  const spec = currentSpec(index, "ai.design");
  const parsed = spec ? parseFormSchema(spec.paramsSchema) : null;
  return parsed ? pickFields(parsed, fields) : null;
}

export function triggerSchema(index: NodeTypeIndex): ParsedSchema | null {
  const spec = currentSpec(index, "trigger.manual");
  return spec ? parseFormSchema(spec.runInputsSchema) : null;
}
