import { describe, expect, it } from "vitest";
import { MIN_CLAUDE_VERSION, outdatedText, stepErrorHint, stepErrorTitle } from "@/lib/format";

describe("단계 오류 문구", () => {
  it("CLAUDE_TOO_OLD는 한국어 제목과 claude update 안내", () => {
    expect(stepErrorTitle("CLAUDE_TOO_OLD")).toBe("Claude Code 버전이 낮음");
    const hint = stepErrorHint("CLAUDE_TOO_OLD");
    expect(hint).toContain("claude update");
    expect(hint).toContain(MIN_CLAUDE_VERSION);
  });

  it("INTERNAL은 한국어 제목과 서버 로그 안내", () => {
    expect(stepErrorTitle("INTERNAL")).toBe("서버 내부 오류");
    expect(stepErrorHint("INTERNAL")).toContain("서버 로그");
  });

  it("모르는 코드·없는 코드는 null", () => {
    expect(stepErrorTitle("SOMETHING_NEW")).toBeNull();
    expect(stepErrorHint("SOMETHING_NEW")).toBeNull();
    expect(stepErrorTitle(null)).toBeNull();
    expect(stepErrorHint(undefined)).toBeNull();
  });

  it("버전 상태 글", () => {
    expect(outdatedText(true)).toBe("오래됨");
    expect(outdatedText(false)).toBe("최신");
    expect(outdatedText(null)).toBe("-");
  });
});
