/**
 * 단계 블록(설계 docs/specs/2026-12-18-stage-blocks.md): 단계 설정의 모양, 블록 요약, 켜고 끄는 규칙.
 * 그래프는 서버가 만든다(POST /api/flows/compile). 여기서는 화면에 보일 것만 정한다.
 */

import type { Issue, StepStatus } from "@/lib/types";

export type Runner = "claude" | "codex";

export interface Stages {
  version: 1;
  trigger: { kind: "manual" | "label"; defaultRepo: string; repo: string; label: string; pollMinutes: number };
  design: {
    runner: Runner;
    model: string;
    skills: string[];
    extraInstructions: string;
    language: "auto" | "ko" | "en";
    approval: boolean;
    maxLoops: number;
  };
  implement: {
    enabled: boolean;
    runner: Runner;
    model: string;
    skills: string[];
    extraInstructions: string;
    maxTurns: number;
    review: boolean;
    reviewBlockOn: "blocker" | "major";
    maxLoops: number;
  };
  test: { enabled: boolean; maxLoops: number };
  pr: {
    enabled: boolean;
    draft: boolean;
    docPath: string | null;
    branchPrefix: string | null;
    waitCi: boolean;
    ciPollSeconds: number;
    ciTimeoutMinutes: number;
    prFeedback: boolean;
    feedbackPollMinutes: number;
    feedbackTimeoutHours: number;
    maxLoops: number;
  };
  merge: { enabled: boolean; method: "merge" | "squash" | "rebase" };
}

export type BlockId = "design" | "implement" | "test" | "pr" | "merge";

export const BLOCKS: readonly { id: BlockId; icon: string; title: string }[] = [
  { id: "design", icon: "📋", title: "설계" },
  { id: "implement", icon: "🔨", title: "구현" },
  { id: "test", icon: "✅", title: "테스트" },
  { id: "pr", icon: "🚀", title: "PR" },
  { id: "merge", icon: "🔀", title: "병합" },
];

export const LOOP_MAX = 5;

export function defaultStages(): Stages {
  return {
    version: 1,
    trigger: { kind: "manual", defaultRepo: "", repo: "", label: "autoco", pollMinutes: 5 },
    design: { runner: "claude", model: "", skills: [], extraInstructions: "", language: "auto", approval: true, maxLoops: 2 },
    implement: {
      enabled: true,
      runner: "claude",
      model: "",
      skills: [],
      extraInstructions: "",
      maxTurns: 80,
      review: true,
      reviewBlockOn: "blocker",
      maxLoops: 2,
    },
    test: { enabled: true, maxLoops: 2 },
    pr: {
      enabled: true,
      draft: false,
      docPath: null,
      branchPrefix: null,
      waitCi: false,
      ciPollSeconds: 60,
      ciTimeoutMinutes: 60,
      prFeedback: false,
      feedbackPollMinutes: 5,
      feedbackTimeoutHours: 24,
      maxLoops: 2,
    },
    merge: { enabled: false, method: "merge" },
  };
}

export function isEnabled(stages: Stages, block: BlockId): boolean {
  return block === "design" ? true : stages[block].enabled;
}

/** 블록을 켤 수 없는 이유(켤 수 있으면 null). 설계 1장의 조건. */
export function enableBlocker(stages: Stages, block: BlockId): string | null {
  if ((block === "test") && !stages.implement.enabled) return "구현을 먼저 켜세요(실패하면 구현으로 돌아갑니다)";
  if (block === "merge" && !stages.pr.enabled) return "PR을 먼저 켜세요";
  if (block === "pr" && !stages.implement.enabled && !stages.design.approval) return "구현이 꺼져 있으면 설계 승인을 켜야 설계 문서 PR을 만듭니다";
  return null;
}

/** 블록을 끌 수 없는 이유(끌 수 있으면 null). */
export function disableBlocker(stages: Stages, block: BlockId): string | null {
  if (block === "design") return "설계는 늘 켜져 있습니다";
  if (block === "implement" && stages.pr.enabled && !stages.design.approval) return "PR이 켜져 있으면 설계 승인을 먼저 켜야 구현을 끌 수 있습니다";
  return null;
}

/**
 * 블록을 켜거나 끈 설정. 끌 때 그 블록에 기대는 것(구현을 끄면 테스트·CI·PR 리뷰, PR을 끄면 병합)도 함께 끈다.
 */
export function setBlock(stages: Stages, block: BlockId, enabled: boolean): Stages {
  if (block === "design") return stages;
  const next: Stages = { ...stages, [block]: { ...stages[block], enabled } };
  if (!enabled && block === "implement") {
    next.test = { ...next.test, enabled: false };
    next.pr = { ...next.pr, waitCi: false, prFeedback: false };
  }
  if (!enabled && block === "pr") next.merge = { ...next.merge, enabled: false };
  return next;
}

/** 작업 스위치를 켤 수 없는 이유(켤 수 있으면 null). */
export function taskBlocker(stages: Stages, task: "approval" | "waitCi" | "prFeedback", on: boolean): string | null {
  if (task === "approval" && !on && stages.pr.enabled && !stages.implement.enabled) return "설계 문서 PR은 설계 승인이 있어야 합니다";
  if ((task === "waitCi" || task === "prFeedback") && on && !stages.implement.enabled) return "구현이 켜져 있어야 합니다(실패하면 구현으로 돌아갑니다)";
  return null;
}

function loops(n: number, what: string): string {
  return n > 0 ? `${what} 최대 ${n}회` : `${what} 없음`;
}

/** 카드에 보일 요약(최대 3줄). */
export function blockSummary(stages: Stages, block: BlockId, runnerTitle: (runner: Runner, model: string) => string): string[] {
  const s = stages;
  switch (block) {
    case "design":
      return [
        s.design.approval ? `사람 승인 · ${loops(s.design.maxLoops, "반려")}` : "승인 없이 진행",
        runnerTitle(s.design.runner, s.design.model),
        s.design.skills.length > 0 ? `스킬 ${s.design.skills.length}개` : "",
      ].filter(Boolean);
    case "implement":
      if (!s.implement.enabled) return ["꺼짐"];
      return [
        s.implement.review ? `AI 리뷰 · ${loops(s.implement.maxLoops, "다시 구현")}` : "리뷰 없음",
        runnerTitle(s.implement.runner, s.implement.model),
        s.implement.skills.length > 0 ? `스킬 ${s.implement.skills.length}개` : "",
      ].filter(Boolean);
    case "test":
      return s.test.enabled ? ["로컬 검사", loops(s.test.maxLoops, "실패 시 다시 구현")] : ["꺼짐"];
    case "pr":
      if (!s.pr.enabled) return ["꺼짐"];
      return [
        s.implement.enabled ? (s.pr.draft ? "코드 PR(초안)" : "코드 PR") : "설계 문서 PR",
        [s.pr.waitCi ? "CI 기다림" : "", s.pr.prFeedback ? "PR 리뷰 반영" : ""].filter(Boolean).join(" · "),
      ].filter(Boolean);
    case "merge":
      return s.merge.enabled ? ["사람 승인 뒤 병합", s.merge.method] : ["꺼짐"];
  }
}

/** 되돌림 요약 한 줄(켜진 것만). */
export function loopSummary(stages: Stages): string[] {
  const s = stages;
  const out: string[] = [];
  if (s.design.approval && s.design.maxLoops > 0) out.push(`반려하면 다시 설계 ${s.design.maxLoops}회`);
  if (s.implement.enabled && s.implement.review && s.implement.maxLoops > 0) out.push(`리뷰 지적 시 다시 구현 ${s.implement.maxLoops}회`);
  if (s.test.enabled && s.test.maxLoops > 0) out.push(`검사 실패 시 다시 구현 ${s.test.maxLoops}회`);
  if (s.pr.enabled && (s.pr.waitCi || s.pr.prFeedback) && s.pr.maxLoops > 0) out.push(`CI·PR 리뷰 지적 시 다시 구현 ${s.pr.maxLoops}회`);
  return out;
}

/** 서버가 만든 노드 id → 블록(단계 설정 규칙의 id, 서버 core/stages.py와 같다). */
export function blockOfNode(nodeId: string): BlockId | null {
  if (nodeId === "trigger" || nodeId === "clone" || nodeId === "runner" || nodeId === "design" || nodeId === "design-approve") return "design";
  if (nodeId === "design-runner" || nodeId.startsWith("design-skill-")) return "design";
  if (nodeId === "implement" || nodeId === "review" || nodeId === "impl-runner" || nodeId.startsWith("impl-skill-")) return "implement";
  if (nodeId === "check") return "test";
  if (nodeId === "pr" || nodeId === "ci" || nodeId === "pr-feedback") return "pr";
  if (nodeId === "merge" || nodeId === "merge-approve") return "merge";
  return null;
}

/** 블록마다 검증 문제(노드가 없는 문제, 예: 되돌림 수 초과는 null 칸으로). */
export function issuesByBlock(issues: Issue[]): Map<BlockId | null, Issue[]> {
  const map = new Map<BlockId | null, Issue[]>();
  for (const issue of issues) {
    const block = issue.nodeId ? blockOfNode(issue.nodeId) : null;
    map.set(block, [...(map.get(block) ?? []), issue]);
  }
  return map;
}

// 실행 상태(이슈 화면·실행 상세): 블록 색은 그 블록에 든 단계들의 상태를 합친 것(설계 5장)
const STATUS_ORDER: readonly StepStatus[] = ["FAILED", "REJECTED", "CANCELLED", "WAITING_HUMAN", "RUNNING", "PENDING", "SUCCEEDED", "SKIPPED"];

/** 여러 단계 상태 중 앞선 것: 실패 > 승인 대기 > 진행 중 > 대기 > 성공 > 건너뜀. 없으면 null. */
export function mergeStatus(statuses: readonly StepStatus[]): StepStatus | null {
  for (const status of STATUS_ORDER) if (statuses.includes(status)) return status;
  return null;
}

export interface BlockRunState {
  status: StepStatus;
  /** 그 블록 단계들의 가장 큰 회차(0부터, 되돌림이 일어나면 1 이상) */
  iteration: number;
}

/**
 * 노드별 상태·회차 → 블록별. `roles`는 실행 그래프의 노드 id → 단계 설정의 노드 id(POST /api/flows/infer).
 * 역할이 없는 노드는 그 id 그대로 블록을 가린다.
 */
export function blockRunStates(
  statusByNode: Record<string, StepStatus>,
  iterationByNode: Record<string, number>,
  roles: Record<string, string>,
): Map<BlockId, BlockRunState> {
  const statuses = new Map<BlockId, StepStatus[]>();
  const iterations = new Map<BlockId, number>();
  for (const [nodeId, status] of Object.entries(statusByNode)) {
    const block = blockOfNode(roles[nodeId] ?? nodeId);
    if (!block) continue;
    statuses.set(block, [...(statuses.get(block) ?? []), status]);
    iterations.set(block, Math.max(iterations.get(block) ?? 0, iterationByNode[nodeId] ?? 0));
  }
  const out = new Map<BlockId, BlockRunState>();
  for (const [block, list] of statuses) {
    const status = mergeStatus(list);
    if (status) out.set(block, { status, iteration: iterations.get(block) ?? 0 });
  }
  return out;
}

/** 그 블록에 든 노드 id(실행 그래프의 id, 그래프 순서). */
export function nodesOfBlock(nodeIds: readonly string[], roles: Record<string, string>, block: BlockId): string[] {
  return nodeIds.filter((id) => blockOfNode(roles[id] ?? id) === block);
}
