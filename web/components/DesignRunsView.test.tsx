import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DesignRunsView } from "@/components/DesignRunsView";
import type { DesignRunSummary } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

afterEach(cleanup);

function run(over: Partial<DesignRunSummary>): DesignRunSummary {
  return {
    id: "r".repeat(32),
    flowId: "f".repeat(32),
    flowName: "예제 흐름",
    flowVersion: 1,
    status: "SUCCEEDED",
    inputs: { repo: "octo/hello", issue: 12 },
    cancelRequested: false,
    createdAt: "2026-12-06T00:00:00Z",
    startedAt: null,
    finishedAt: null,
    designTitle: "덧셈 함수 문서화",
    prUrl: "https://github.com/octo/hello/pull/7",
    design: { flowId: "f".repeat(32), runner: "claude", model: "", skills: [], language: "ko", extraInstructions: "" },
    skills: [
      { id: "1".repeat(32), name: "doc-style", contentHash: "a".repeat(64), available: true },
      { id: "2".repeat(32), name: "지운 스킬", contentHash: "b".repeat(64), available: false },
    ],
    ...over,
  };
}

describe("DesignRunsView", () => {
  it("설계 제목·레포·스킬·PR 링크·같은 설정으로 다시를 보인다", async () => {
    const { wrapper } = fakeApi({
      "GET /api/design/runs": {
        runs: [run({}), run({ id: "s".repeat(32), designTitle: null, prUrl: "javascript:alert(1)", skills: [] })],
      },
    });
    render(<DesignRunsView />, { wrapper });
    const table = await screen.findByTestId("design-run-table");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    const first = rows[0];
    expect(within(first).getByText("octo/hello #12")).toBeTruthy();
    expect(within(first).getByRole("link", { name: "덧셈 함수 문서화" }).getAttribute("href")).toBe(`/runs/detail/?id=${"r".repeat(32)}`);
    expect(within(first).getByText("지운 스킬").className).toContain("skill-tag-gone");
    expect(within(first).getByRole("link", { name: "PR 열기" }).getAttribute("href")).toBe("https://github.com/octo/hello/pull/7");
    expect(within(first).getByRole("link", { name: "같은 설정으로 다시" }).getAttribute("href")).toBe(`/design/new/?rerun=${"r".repeat(32)}`);
    const second = rows[1];
    expect(within(second).queryByRole("link", { name: "PR 열기" })).toBeNull();
    expect(within(second).getByText("(제목 없음)")).toBeTruthy();
    expect(within(second).getByText("기본만")).toBeTruthy();
  });

  it("빈 기록이면 새 설계로 안내한다", async () => {
    const { wrapper } = fakeApi({ "GET /api/design/runs": { runs: [] } });
    render(<DesignRunsView />, { wrapper });
    expect(await screen.findByTestId("design-runs-empty")).toBeTruthy();
  });
});
