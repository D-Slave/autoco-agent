// 레포 작업 공간: 첫 화면은 레포(왼쪽 레포 목록), 레포를 누르면 GitHub 이슈(가짜 gh, PR은 빠짐)와 이슈별 진행 상태,
// 이슈를 누르면 이슈 상세(왼쪽 레포 목록 없이 캔버스가 중심). 실행이 없으면 흐름이 편집 캔버스로 열려(오른쪽은 노드 추가 메뉴) 노드를 이번 실행에만
// 고치고, [실행]하면 레포·이슈 번호를 채워 바로 시작한다. 같은 화면에서 진행 단계 줄·캔버스·승인 상자·단계 표를 보고 승인하고,
// [다시 고쳐 실행]은 그 실행의 그래프를 편집으로 다시 연다. 왼쪽 목록에는 승인 대기 수가 보인다.
// 이슈 화면의 설계 시작은 레포·이슈가 고정된 설계 양식을 열고, 시작하면 같은 이슈 화면으로 돌아온다.
import { expect, test } from "@playwright/test";
import { canvasNode, EXAMPLE_FLOW_NAME, openWithKey, putFakeApi, removeFakeApi, setClaudeScenario, state } from "./helpers";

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
    body: "## 원하는 것\n\nadd 함수 사용법을 적는다",
    ...extra,
  };
}

test("레포 → 이슈 목록 → 이슈 상세에서 실행하고 그 자리에서 승인한다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  setClaudeScenario("design-ok");
  putFakeApi(ISSUES, [issue(1, "add 함수 문서화"), issue(8, "PR은 빠진다", { pull_request: { url: "x" } }), issue(3, "<b>태그</b> 제목")]);
  putFakeApi(`${ISSUES}/1`, issue(1, "add 함수 문서화"));
  try {
    await openWithKey(page);
    // 레포가 없으면 등록(레포 관리)
    await page.goto(`${state().baseUrl}/repos/manage/`);
    await expect(page.getByRole("heading", { name: "레포 관리" })).toBeVisible();
    const table = page.getByTestId("repo-table");
    await expect(table.or(page.getByText("등록한 레포가 없습니다. 레포 추가로 시작하세요."))).toBeVisible();
    if ((await table.locator('tr[data-repo="octo/hello"]').count()) === 0) {
      await page.getByRole("button", { name: "+ 레포 추가" }).click();
      const add = page.getByRole("dialog", { name: "레포 추가" });
      await add.getByRole("tab", { name: "owner/name" }).click();
      await add.locator("#repo-add-name").fill("octo/hello");
      await add.getByRole("button", { name: "등록" }).click();
    }

    // 첫 화면(브랜드 링크)은 레포 작업 공간: 왼쪽 목록에서 레포를 누르면 이슈 목록
    await page.getByRole("link", { name: "autoco-agent" }).click();
    const side = page.getByTestId("repo-side");
    await side.locator('[data-repo="octo/hello"]').click();
    await page.waitForURL(/\/repos\/detail\/\?id=[0-9a-f]{32}$/);
    const board = page.getByTestId("issue-table");
    await expect(page.getByTestId("board-repo")).toHaveText("octo/hello");
    await expect(board.locator("tr[data-issue]")).toHaveCount(2);
    await expect(board.locator('tr[data-issue="3"]')).toContainText("<b>태그</b> 제목"); // 글자로만
    // 왼쪽 목록의 승인 대기 수(앞선 시험이 남긴 실행이 있을 수 있다): 이 시험의 실행이 승인을 기다리면 하나 는다
    const waitingBadge = side.getByTestId("repo-side-link").filter({ has: page.locator('[data-repo="octo/hello"]') }).locator(".tone-warn");
    const waitingBefore = (await waitingBadge.count()) > 0 ? Number(await waitingBadge.textContent()) : 0;

    // 이슈 #1 → 이슈 상세: 왼쪽 레포 목록 없이, 흐름이 편집 캔버스로 열린다(본문은 접혀 아래에)
    await board.locator('tr[data-issue="1"]').getByTestId("issue-open").click();
    await page.waitForURL(/\/repos\/issue\/\?id=[0-9a-f]{32}&n=1$/);
    const detail = page.getByTestId("issue-detail");
    await expect(detail.getByRole("heading", { level: 1 })).toContainText("add 함수 문서화");
    await expect(page.getByTestId("repo-side")).toHaveCount(0);
    await expect(page.getByTestId("issue-body")).toContainText("add 함수 사용법을 적는다");
    // 실행이 없으면 바로 편집 상태(앞선 시험이 이 이슈로 돌린 실행이 있으면 실행 상태 → 다시 고쳐 실행)
    const reedit = detail.getByTestId("issue-reedit");
    await expect(detail.getByTestId("issue-workspace").or(reedit)).toBeVisible();
    if (await reedit.isVisible()) await reedit.click();
    // 지난번에 쓴 흐름이면 이름 뒤에 표시가 붙는다
    const flowSelect = detail.getByTestId("issue-run-flow");
    const exampleId = (await flowSelect.locator("option", { hasText: EXAMPLE_FLOW_NAME }).first().getAttribute("value")) ?? "";
    await flowSelect.selectOption(exampleId);
    const toolbar = page.getByTestId("issue-run-toolbar");
    const sidePanel = page.getByTestId("issue-side-panel");
    await expect(sidePanel.getByTestId("palette")).toContainText("노드 추가");

    // 노드를 누르면 오른쪽 칸이 속성으로: 고친 것은 이번 실행에만 쓰고 원본은 그대로
    await canvasNode(page, "design").click();
    await page.locator("#param-design-extraInstructions").fill("이번 실행만 쓰는 지시");
    await expect(toolbar.getByTestId("run-copy-edited")).toBeVisible();
    await expect(page.getByTestId("validation")).toHaveAttribute("data-valid", "true");
    await sidePanel.getByTestId("back-to-palette").click();
    await expect(sidePanel.getByTestId("palette")).toBeVisible();
    const flowId = await flowSelect.inputValue();
    // 레포·이슈 번호로 입력이 다 채워지니 창 없이 바로 시작한다
    await toolbar.getByTestId("issue-run-start").click();

    // 같은 이슈 화면에 실행이 들어온다: 진행 단계 줄 → 캔버스(오른쪽은 단계 상세 안내) → 승인 상자 → 단계 표
    await page.waitForURL(/\/repos\/issue\/\?id=[0-9a-f]{32}&n=1&run=[0-9a-f]{32}$/);
    const run = detail.getByTestId("run-detail");
    const firstRunId = new URL(page.url()).searchParams.get("run") ?? "";
    const runGraph = (await (await page.request.get(`${state().baseUrl}/api/runs/${firstRunId}`)).json()) as {
      graph: { nodes: { id: string; params: Record<string, unknown> }[] };
      inputs: Record<string, unknown>;
    };
    expect(runGraph.graph.nodes.find((n) => n.id === "design")?.params.extraInstructions).toBe("이번 실행만 쓰는 지시");
    expect(runGraph.inputs).toMatchObject({ repo: "octo/hello", issue: 1 });
    const original = await (await page.request.get(`${state().baseUrl}/api/flows/${flowId}/export`)).text();
    expect(original).not.toContain("이번 실행만 쓰는 지시");
    await expect(run.getByTestId("run-side-hint")).toBeVisible();
    await expect(run.getByTestId("step-table")).toContainText("design");
    const approval = run.getByTestId("approval-box");
    await expect(approval).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("stage-line").locator('[data-node="approve"]')).toHaveAttribute("data-status", "WAITING_HUMAN");
    await expect(approval.getByTestId("spec-report")).toBeVisible();
    // 왼쪽 목록(레포 화면): 승인 대기가 하나 늘었다
    await detail.locator(".breadcrumb a").first().click();
    await expect(waitingBadge).toHaveText(String(waitingBefore + 1), { timeout: 20_000 });
    await page.goBack();
    await page.waitForURL(/&run=[0-9a-f]{32}$/);

    // 승인 → 설계 PR까지 끝나면 이슈는 끝남, 실행 기록에 PR
    await approval.getByRole("button", { name: "승인" }).click();
    await expect(page.getByTestId("stage-line").locator('[data-node="pr"]')).toHaveAttribute("data-status", "SUCCEEDED", { timeout: 40_000 });
    await expect(page.getByTestId("issue-runs")).toContainText("PR #7");

    // 다시 고쳐 실행: 그 실행의 그래프(이번 실행에 고친 것 포함)를 편집으로 연다. 편집 닫기로 실행 보기로 돌아온다
    await run.getByTestId("issue-reedit").click();
    await expect(toolbar.getByTestId("run-copy-edited")).toBeVisible();
    await canvasNode(page, "design").click();
    await expect(page.locator("#param-design-extraInstructions")).toHaveValue("이번 실행만 쓰는 지시");
    await toolbar.getByTestId("issue-run-edit-close").click();
    await expect(detail.getByTestId("run-detail")).toBeVisible();

    // 이슈 목록에서도 끝남
    await detail.locator(".breadcrumb a").first().click();
    await expect(board.locator('tr[data-issue="1"]')).toHaveAttribute("data-phase", "done");

    // 이슈 화면의 설계 시작: 레포·이슈가 고정된 설계 양식 → 시작하면 같은 이슈 화면에서 그 실행을 본다
    await board.locator('tr[data-issue="1"]').getByTestId("issue-open").click();
    await detail.getByTestId("issue-design").click();
    await page.waitForURL(/\/repos\/design\/\?id=[0-9a-f]{32}&n=1$/);
    const designForm = page.getByTestId("new-design-form");
    await expect(designForm.getByTestId("design-fixed-issue")).toHaveText("octo/hello #1");
    await designForm.getByRole("button", { name: "설계 시작" }).click();
    await page.waitForURL(/\/repos\/issue\/\?id=[0-9a-f]{32}&n=1&run=[0-9a-f]{32}$/);
    const designApproval = detail.getByTestId("run-detail").getByTestId("approval-box");
    await expect(designApproval).toBeVisible({ timeout: 30_000 });
    await designApproval.getByRole("button", { name: "반려" }).click();
    await expect(page.getByTestId("stage-line").locator('[data-node="approve"]')).toHaveAttribute("data-status", "REJECTED", { timeout: 20_000 });
  } finally {
    removeFakeApi(ISSUES);
    removeFakeApi(`${ISSUES}/1`);
  }
  // 다른 시험의 상태(시작하기)를 그대로 두도록 레포를 목록에서 지운다
  await page.goto(`${state().baseUrl}/repos/manage/`);
  await page.getByTestId("repo-table").locator('tr[data-repo="octo/hello"]').getByRole("button", { name: "지우기" }).click();
  await expect(page.locator('tr[data-repo="octo/hello"]')).toHaveCount(0);
});
