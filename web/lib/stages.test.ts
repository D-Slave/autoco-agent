import { describe, expect, it } from "vitest";
import {
  blockOfNode,
  blockRunStates,
  blockSummary,
  defaultStages,
  disableBlocker,
  enableBlocker,
  issuesByBlock,
  loopSummary,
  mergeStatus,
  nodesOfBlock,
  setBlock,
  taskBlocker,
} from "@/lib/stages";
import type { Issue } from "@/lib/types";

const title = (runner: string, model: string) => `${runner}${model ? `/${model}` : ""}`;

describe("단계 블록", () => {
  it("구현을 끄면 거기에 기대는 테스트·CI·PR 리뷰도 끈다", () => {
    const on = { ...defaultStages(), pr: { ...defaultStages().pr, waitCi: true, prFeedback: true } };
    const off = setBlock(on, "implement", false);
    expect(off.implement.enabled).toBe(false);
    expect(off.test.enabled).toBe(false);
    expect(off.pr.waitCi).toBe(false);
    expect(off.pr.prFeedback).toBe(false);
    expect(enableBlocker(off, "test")).toMatch(/구현/);
    expect(taskBlocker(off, "waitCi", true)).toMatch(/구현/);
  });

  it("PR을 끄면 병합도 끄고, 병합은 PR이 있어야 켠다", () => {
    const merged = setBlock(defaultStages(), "merge", true);
    const noPr = setBlock(merged, "pr", false);
    expect(noPr.merge.enabled).toBe(false);
    expect(enableBlocker(noPr, "merge")).toMatch(/PR/);
    expect(enableBlocker(merged, "merge")).toBeNull();
  });

  it("설계 문서 PR은 설계 승인이 있어야 한다", () => {
    const docPr = setBlock(defaultStages(), "implement", false);
    expect(taskBlocker(docPr, "approval", false)).toMatch(/승인/);
    const noApproval = { ...defaultStages(), design: { ...defaultStages().design, approval: false } };
    expect(disableBlocker(noApproval, "implement")).toMatch(/승인/);
    expect(disableBlocker(defaultStages(), "design")).toMatch(/늘/);
  });

  it("카드 요약과 되돌림 줄", () => {
    const s = defaultStages();
    expect(blockSummary(s, "design", title)).toEqual(["사람 승인 · 반려 최대 2회", "claude"]);
    expect(blockSummary(s, "pr", title)).toEqual(["코드 PR"]);
    expect(blockSummary(setBlock(s, "implement", false), "pr", title)).toEqual(["설계 문서 PR"]);
    expect(blockSummary(s, "merge", title)).toEqual(["꺼짐"]);
    expect(loopSummary(s)).toEqual(["반려하면 다시 설계 2회", "리뷰 지적 시 다시 구현 2회", "검사 실패 시 다시 구현 2회"]);
  });

  it("검증 문제를 블록으로 나눈다(노드 없는 문제는 null)", () => {
    const issue = (nodeId: string | null): Issue => ({ code: "X", message: "", nodeId, edgeIndex: null, port: null, field: null });
    const map = issuesByBlock([issue("impl-skill-1"), issue("review"), issue("ci"), issue(null), issue("design-runner")]);
    expect(map.get("implement")?.length).toBe(2);
    expect(map.get("pr")?.length).toBe(1);
    expect(map.get("design")?.length).toBe(1);
    expect(map.get(null)?.length).toBe(1);
    expect(blockOfNode("merge-approve")).toBe("merge");
    expect(blockOfNode("something")).toBeNull();
  });
});

describe("블록 실행 상태", () => {
  it("실패 > 승인 대기 > 진행 중 > 대기 > 성공 > 건너뜀", () => {
    expect(mergeStatus(["SUCCEEDED", "FAILED", "RUNNING"])).toBe("FAILED");
    expect(mergeStatus(["SUCCEEDED", "WAITING_HUMAN", "RUNNING"])).toBe("WAITING_HUMAN");
    expect(mergeStatus(["SUCCEEDED", "PENDING"])).toBe("PENDING");
    expect(mergeStatus(["SKIPPED", "SUCCEEDED"])).toBe("SUCCEEDED");
    expect(mergeStatus([])).toBeNull();
  });

  it("실행 그래프의 노드 id를 역할로 블록에 모으고 가장 큰 회차를 쓴다", () => {
    const roles = { approve: "design-approve", runner: "runner" };
    const states = blockRunStates(
      { trigger: "SUCCEEDED", design: "SUCCEEDED", approve: "WAITING_HUMAN", implement: "PENDING", check: "PENDING" },
      { design: 1, approve: 1 },
      roles,
    );
    expect(states.get("design")).toEqual({ status: "WAITING_HUMAN", iteration: 1 });
    expect(states.get("implement")).toEqual({ status: "PENDING", iteration: 0 });
    expect(states.get("test")?.status).toBe("PENDING");
    expect(states.has("pr")).toBe(false);
    expect(nodesOfBlock(["trigger", "approve", "implement"], roles, "design")).toEqual(["trigger", "approve"]);
  });
});
