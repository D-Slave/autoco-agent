import { describe, expect, it } from "vitest";
import { pendingCount, repoCheckDetail } from "@/components/SetupView";
import type { SetupReport } from "@/lib/types";

describe("pendingCount", () => {
  it("counts only action items", () => {
    const report: SetupReport = {
      done: false,
      items: [
        { key: "claude", status: "ok", title: "", detail: null, fix: null },
        { key: "gh", status: "action", title: "", detail: null, fix: "gh auth login" },
        { key: "gitIdentity", status: "optional", title: "", detail: null, fix: null },
        { key: "repoCheck", status: "action", title: "", detail: null, fix: null },
      ],
    };
    expect(pendingCount(report)).toBe(2);
    expect(pendingCount(null)).toBe(0);
  });
});

describe("repoCheckDetail", () => {
  it("turns config error codes into readable text", () => {
    expect(repoCheckDetail("checksConfig", "CHECKS_NOT_CONFIGURED")).toContain("기본 브랜치에 없습니다");
    expect(repoCheckDetail("checksConfig", "CHECKS_CONFIG_INVALID: checks: List should have at least 1 item")).toBe(
      "형식에 맞지 않습니다: checks: List should have at least 1 item",
    );
    expect(repoCheckDetail("checksConfig", "setup 1개, checks 2개")).toBe("setup 1개, checks 2개");
    expect(repoCheckDetail("push", "write")).toBe("write");
    expect(repoCheckDetail("label", null)).toBeNull();
  });
});
