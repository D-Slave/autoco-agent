import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ToolTable, toolHint, toolProblem } from "@/components/EnvironmentView";
import { CLAUDE_OUTDATED_HINT } from "@/lib/format";
import type { ToolInfo } from "@/lib/types";

afterEach(cleanup);

const OK: ToolInfo = {
  name: "claude",
  required: true,
  installed: true,
  version: "2.1.250 (Claude Code)",
  loggedIn: true,
  outdated: false,
  hint: null,
};

describe("toolProblem (계약 5장: required && (!installed || loggedIn === false || outdated === true))", () => {
  it("필수이고 설치·로그인·버전이 모두 괜찮으면 빨간 표시가 아니다", () => {
    expect(toolProblem(OK)).toBe(false);
  });

  it("필수인데 버전이 낮으면 빨간 표시", () => {
    expect(toolProblem({ ...OK, outdated: true })).toBe(true);
  });

  it("버전을 읽을 수 없으면(null) 빨간 표시가 아니다", () => {
    expect(toolProblem({ ...OK, outdated: null })).toBe(false);
  });

  it("필수인데 없거나 로그인이 안 되면 빨간 표시, 확인 불가(null)는 아니다", () => {
    expect(toolProblem({ ...OK, installed: false })).toBe(true);
    expect(toolProblem({ ...OK, loggedIn: false })).toBe(true);
    expect(toolProblem({ ...OK, loggedIn: null })).toBe(false);
  });

  it("선택 도구는 오래됐거나 없어도 빨간 표시가 아니다", () => {
    expect(toolProblem({ ...OK, name: "codex", required: false, outdated: true, installed: false })).toBe(false);
  });
});

describe("toolHint", () => {
  it("서버 안내를 먼저 쓰고, 버전이 낮은데 안내가 없으면 claude update 안내", () => {
    expect(toolHint({ ...OK, outdated: true, hint: "서버 안내" })).toBe("서버 안내");
    expect(toolHint({ ...OK, outdated: true })).toBe(CLAUDE_OUTDATED_HINT);
    expect(toolHint({ ...OK, outdated: true })).toContain("claude update");
    expect(toolHint(OK)).toBe("");
  });
});

describe("ToolTable", () => {
  it("버전 상태 칸과 빨간 줄을 그린다", () => {
    render(
      <ToolTable
        tools={[
          { ...OK, version: "2.1.100 (Claude Code)", outdated: true, hint: "Claude Code가 너무 오래됐습니다. `claude update`" },
          { name: "gh", required: true, installed: true, version: "gh 2.60.0", loggedIn: true, outdated: null, hint: null },
        ]}
      />,
    );
    const claudeRow = document.querySelector('tr[data-tool="claude"]') as HTMLElement;
    const ghRow = document.querySelector('tr[data-tool="gh"]') as HTMLElement;
    expect(claudeRow.className).toContain("row-bad");
    expect(within(claudeRow).getByTestId("tool-outdated").textContent).toBe("오래됨");
    expect(within(claudeRow).getByText(/claude update/)).toBeTruthy();
    expect(ghRow.className).not.toContain("row-bad");
    expect(within(ghRow).getByTestId("tool-outdated").textContent).toBe("-");
    expect(screen.getByText("버전 상태")).toBeTruthy();
  });

  it("최신이면 '최신' 배지", () => {
    render(<ToolTable tools={[OK]} />);
    expect(screen.getByTestId("tool-outdated").textContent).toBe("최신");
  });
});
