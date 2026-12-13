// 레포별 이슈 보드: 레포를 누르면 GitHub 이슈(가짜 gh, PR은 빠짐)와 이슈별 진행 상태가 보이고,
// 이슈 행에서 흐름을 골라 레포·이슈 번호가 채워진 실행 창으로 시작한다. 승인 대기가 되면 보드에 "승인하러"가 생긴다.
import { expect, test } from "@playwright/test";
import { canvasNode, EXAMPLE_FLOW_NAME, openWithKey, putFakeApi, removeFakeApi, runStatus, setClaudeScenario } from "./helpers";

const ISSUES = "repos/octo/hello/issues";

function issue(number: number, title: string, extra: Record<string, unknown> = {}) {
  return {
    number,
    title,
    state: "open",
    html_url: `https://github.com/octo/hello/issues/${number}`,
    labels: [{ name: "feat" }],
    user: { login: "octo" },
    comments: 0,
    updated_at: "2026-12-13T10:00:00Z",
    ...extra,
  };
}

test("레포의 이슈 보드에서 이슈를 골라 실행하고, 승인 대기가 보드에 보인다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  setClaudeScenario("design-ok");
  putFakeApi(ISSUES, [issue(1, "add 함수 문서화"), issue(8, "PR은 빠진다", { pull_request: { url: "x" } }), issue(3, "<b>태그</b> 제목")]);
  try {
    await openWithKey(page);
    await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "레포" }).click();
    await page.waitForURL(/\/repos\/$/);
    const table = page.getByTestId("repo-table");
    if ((await table.locator('tr[data-repo="octo/hello"]').count()) === 0) {
      await page.getByRole("button", { name: "+ 레포 추가" }).click();
      const add = page.getByRole("dialog", { name: "레포 추가" });
      await add.getByRole("tab", { name: "owner/name" }).click();
      await add.locator("#repo-add-name").fill("octo/hello");
      await add.getByRole("button", { name: "등록" }).click();
    }
    await table.locator('tr[data-repo="octo/hello"]').getByRole("link", { name: "이슈" }).click();
    await page.waitForURL(/\/repos\/detail\/\?id=[0-9a-f]{32}$/);
    const board = page.getByTestId("issue-table");
    await expect(page.getByTestId("board-repo")).toHaveText("octo/hello");
    await expect(board.locator("tr[data-issue]")).toHaveCount(2);
    // 이슈 제목은 글자로만
    await expect(board.locator('tr[data-issue="3"]')).toContainText("<b>태그</b> 제목");

    // 이슈 #1에서 실행 → 흐름 고르기 → 레포·이슈가 채워진 실행 창
    await board.locator('tr[data-issue="1"]').getByTestId("issue-run").click();
    await page.getByTestId("flow-pick").getByRole("button", { name: EXAMPLE_FLOW_NAME }).click();
    const dialog = page.getByRole("dialog", { name: "실행 시작" });
    await expect(dialog.locator("#run-input-repo")).toHaveValue("octo/hello");
    await expect(dialog.locator("#run-input-issue")).toHaveValue("1");
    await dialog.getByRole("button", { name: "실행" }).click();
    await page.waitForURL(/\/runs\/detail\/\?id=[0-9a-f]{32}$/);
    const runUrl = page.url();
    await expect(canvasNode(page, "approve")).toHaveAttribute("data-status", "WAITING_HUMAN", { timeout: 30_000 });

    // 보드로 돌아가면 #1은 승인 대기, "승인하러"가 그 실행으로 간다
    await page.goBack();
    await expect(board.locator('tr[data-issue="1"]')).toHaveAttribute("data-phase", "waiting");
    await page.getByText(/^승인 대기 1$/).click();
    await expect(board.locator("tr[data-issue]")).toHaveCount(1);
    await board.locator('tr[data-issue="1"]').getByTestId("issue-approve").click();
    await expect(page).toHaveURL(runUrl);

    // 뒷정리: 반려로 끝낸다
    const approval = page.getByTestId("approval-box");
    await approval.getByRole("button", { name: "반려" }).click();
    await expect(runStatus(page)).toHaveAttribute("data-status", "REJECTED");
  } finally {
    removeFakeApi(ISSUES);
  }
});
