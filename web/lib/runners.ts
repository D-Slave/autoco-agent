// 실행기(설계 P3): 환경 점검의 실행기 상태와 실행기 노드 그림에 보일 글.

import { enumOptions, parseFormSchema } from "@/lib/schema";
import type { GraphNode, NodeTypeSpec, ToolInfo } from "@/lib/types";

/** 설치돼 있고, 로그인이 안 된 게 아니고, 버전이 낮지 않음. */
export function toolReady(tool: ToolInfo): boolean {
  return tool.installed && tool.loggedIn !== false && tool.outdated !== true;
}

/** 실행기가 하나도 준비되지 않음(실행기는 하나 이상이면 된다, 설계 P3 2장). 옛 서버(실행기 표시 없음)면 false. */
export function noRunnerReady(tools: ToolInfo[]): boolean {
  const runners = tools.filter((t) => t.runner === true);
  return runners.length > 0 && !runners.some(toolReady);
}

export type RunnerState = "ok" | "login" | "outdated" | "missing";

export const RUNNER_STATE_TEXT: Record<RunnerState, string> = {
  ok: "✓ 설치·로그인됨",
  login: "! 로그인 필요",
  outdated: "! 버전 낮음",
  missing: "✗ 없음",
};

/** 환경 점검으로 본 실행기 상태. 점검 결과에 없으면 null(모름). */
export function runnerState(tools: ToolInfo[] | undefined, runner: string): RunnerState | null {
  const tool = tools?.find((t) => t.name === runner);
  if (!tool) return null;
  if (!tool.installed) return "missing";
  if (tool.outdated === true) return "outdated";
  if (tool.loggedIn === false) return "login";
  return "ok";
}

/** 실행기 노드 그림의 글: 고른 실행기 이름과 모델(비우면 CLI 기본). */
export function runnerSummary(spec: NodeTypeSpec, node: GraphNode): { runner: string; title: string; model: string } | null {
  if (spec.source !== true) return null;
  const parsed = parseFormSchema(spec.paramsSchema);
  const field = parsed?.schema.properties.runner;
  if (!field) return null;
  const runner = typeof node.params.runner === "string" ? node.params.runner : String(field.default ?? "");
  const title = enumOptions(field).find((o) => o.value === runner)?.label ?? runner;
  const modelField = parsed?.schema.properties.model;
  const model = typeof node.params.model === "string" ? node.params.model : "";
  const known = modelField?.["x-models"]?.[runner]?.find((m) => m.id === model);
  return { runner, title, model: model === "" ? "CLI 기본 모델" : (known?.title ?? model) };
}

/** 사용량 표의 실행기 이름(서버 등록부의 이름과 같다). 모르는 id는 그대로. */
const RUNNER_NAMES: Record<string, string> = { claude: "Claude", codex: "Codex" };

/** 사용량 표의 한 줄 이름: 실행기 · 모델(비우면 CLI 기본). 실행기를 남기기 전(P3 이전) 단계는 따로. */
export function runnerUsageLabel(runner: string | null, model: string | null): { runner: string; model: string } {
  if (runner === null) return { runner: "기록 없음", model: "P3 전 단계" };
  return { runner: RUNNER_NAMES[runner] ?? runner, model: model ?? "CLI 기본 모델" };
}
