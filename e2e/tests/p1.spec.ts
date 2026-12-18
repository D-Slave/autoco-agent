// P1 끝까지: 예제 흐름 v2 "이슈 → 설계 → 승인 → 구현 → 리뷰 → 검사 → PR".
// 리뷰가 한 번 막는 지적 → 구현으로 되돌아가 고침(그때 샌드박스 밖 쓰기를 시도, 막혀야 한다) → 리뷰 통과 → 검사 통과 → 코드 PR.
// 그리고 흐름 내보내기 → 가져오기. 가짜 claude·gh와 로컬 bare 원격만 쓴다(global-setup.ts, make_world.py).
import { existsSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { canvasNode, fakeGhCalls, forgetFakeOpenPr, openWithKey, remoteBranches, runStatus, setClaudeScenario, showNodes, state } from "./helpers";

test.describe.configure({ mode: "serial" });

const EXAMPLE_V2_NAME = "이슈 → 설계 → 승인 → 구현 → 리뷰 → 검사 → PR";

// 가짜 claude 호출 순서: 설계 → 구현 → 리뷰(막는 지적) → 구현(고침 + 탈출 시도) → 리뷰(통과)
const SCENARIO = "design-ok\nimplement-ok\nreview-block\nimplement-escape\nreview-approve\n";

function acceptDialogs(page: Page): void {
  page.on("dialog", (dialog) => void dialog.accept());
}

function exampleRow(page: Page) {
  return page.getByTestId("flow-table").locator("tr", { hasText: EXAMPLE_V2_NAME });
}

async function selectStep(page: Page, nodeId: string) {
  await canvasNode(page, nodeId).click();
  const detail = page.getByTestId("step-detail");
  await expect(detail.locator("h3").first()).toContainText(nodeId);
  return detail;
}

test("예제 흐름 v2: 리뷰 지적으로 한 번 되돌아가 고친 뒤 검사를 통과하고 코드 PR을 연다", async ({ page }) => {
  acceptDialogs(page);
  setClaudeScenario(SCENARIO);
  forgetFakeOpenPr(); // P0 테스트가 연 설계 PR을 이 브랜치의 PR로 착각하지 않게
  await openWithKey(page);
  const prCreatesBefore = fakeGhCalls().filter((args) => args[0] === "pr" && args[1] === "create").length;

  const row = exampleRow(page);
  await expect(row.locator(".badge").first()).toHaveText("통과");
  await row.getByRole("button", { name: "실행" }).click();
  const dialog = page.getByRole("dialog", { name: "실행 시작" });
  await dialog.locator("#run-input-repo").fill("octo/hello");
  await dialog.locator("#run-input-issue").fill("2");
  await dialog.getByRole("button", { name: "실행" }).click();
  await page.waitForURL(/\/runs\/detail\/\?id=[0-9a-f]{32}$/);
  // 실행 상세도 단계 블록으로 열린다(설계 → 구현 → 테스트 → PR). 블록을 누르면 그 블록 단계들의 결과
  await expect(page.getByTestId("stage-board")).toBeVisible();
  await expect(page.getByTestId("stage-implement")).toHaveAttribute("data-enabled", "true");
  await page.getByTestId("stage-design").click();
  await expect(page.getByTestId("run-block-result")).toContainText("설계");
  await showNodes(page);
  const runId = new URL(page.url()).searchParams.get("id") ?? "";

  // 설계 승인: 무엇을 승인하는지(설계 글) 보이고, 승인 전에는 구현이 시작하지 않는다
  const approval = page.getByTestId("approval-box");
  await expect(approval).toBeVisible({ timeout: 30_000 });
  await expect(approval.locator('[data-subject="spec"]')).toContainText("덧셈 함수 문서화");
  // 사람용 요약이 맨 위에 보이고 상세 설계·태스크는 접혀 있다. 캔버스는 승인 상자보다 위
  const subject = approval.locator('[data-subject="spec"]');
  await expect(subject.getByTestId("spec-report")).toContainText("덧셈 함수 쓰는 법을 안내 문서에 적습니다");
  await expect(subject.getByTestId("spec-detail")).not.toHaveAttribute("open");
  await expect(subject.getByTestId("spec-tasks")).not.toHaveAttribute("open");
  const canvasTop = (await page.locator(".run-grid").boundingBox())?.y ?? Infinity;
  expect(canvasTop).toBeLessThan((await approval.boundingBox())?.y ?? -Infinity);
  await expect(approval).toContainText("반려하면 메모가 지적이 되어 앞 단계로 되돌아갑니다");
  await expect(canvasNode(page, "implement")).toHaveAttribute("data-status", "PENDING");
  await approval.getByRole("button", { name: "승인" }).click();

  // 구현 → 리뷰(지적) → 구현 회차 2 → 리뷰 회차 2(통과) → 검사 → PR
  await expect(runStatus(page)).toHaveAttribute("data-status", "SUCCEEDED", { timeout: 120_000 });
  for (const node of ["design", "approve", "implement", "review", "check", "pr"]) {
    await expect(canvasNode(page, node)).toHaveAttribute("data-status", "SUCCEEDED");
  }
  await expect(canvasNode(page, "implement")).toContainText("회차 2");
  await expect(canvasNode(page, "review")).toContainText("회차 2");
  await expect(canvasNode(page, "check")).not.toContainText("회차 2");
  // 되돌림 연결 글: 쓴 횟수/상한(리뷰 → 구현만 한 번 썼다)
  const labels = page.locator(".react-flow__edge-text");
  await expect(labels.filter({ hasText: "↺ 1/2" })).toHaveCount(1);
  await expect(labels.filter({ hasText: "↺ 0/2" })).toHaveCount(2);

  // 리뷰: 지난 회차(1)의 지적 목록, 이번 회차는 통과
  let detail = await selectStep(page, "review");
  const history = detail.getByTestId("step-history");
  await expect(history).toContainText("지난 회차 1개");
  await history.locator("details summary").first().click();
  const feedback = history.getByTestId("feedback-view");
  await expect(feedback).toContainText("지적 2개");
  await expect(feedback.locator('[data-severity="blocker"]')).toContainText("테스트를 추가하세요");

  // 구현: 이번 회차 변경에 고친 파일까지, 파일을 누르면 diff 텍스트
  detail = await selectStep(page, "implement");
  await expect(detail.locator("p .iteration-tag").first()).toHaveText("회차 2");
  const files = detail.getByTestId("change-view").first().getByTestId("change-files");
  for (const path of ["README.md", "USAGE.md", "FIX.md"]) {
    await expect(files.locator(`tr[data-file="${path}"]`)).toBeVisible();
  }
  await files.locator('tr[data-file="FIX.md"]').getByRole("button", { name: "diff" }).click();
  await expect(detail.getByTestId("diff-text").first()).toContainText("+고쳤다");
  // 고치는 회차의 가짜 claude는 .git 훅·프롬프트 폴더·작업 폴더 밖에 쓰려 했다: 샌드박스가 막았다
  const runDir = join(state().home, "runs", runId);
  expect(existsSync(join(runDir, "repo", "FIX.md"))).toBe(true);
  expect(existsSync(join(runDir, "repo", ".git", "hooks", "post-checkout"))).toBe(false);
  expect(existsSync(join(runDir, "prompts", "evil.md"))).toBe(false);
  expect(existsSync(join(state().home, "runs", "escape.txt"))).toBe(false);

  // 검사: 레포 설정 파일의 명령별 결과
  detail = await selectStep(page, "check");
  const checks = detail.getByTestId("check-results");
  await expect(checks).toContainText("사용법 문서");
  await expect(checks).toContainText("통과");

  // PR: 구현 브랜치를 원격에 올리고 PR을 한 번만 열었다. 로컬 검사는 그 커밋에서 통과
  detail = await selectStep(page, "pr");
  await expect(detail.locator(".pr-view")).toContainText("PR #7");
  await expect(detail.locator(".pr-view")).toContainText("로컬 검사 통과");
  const branch = `autoco-agent/issue-2-${runId.slice(0, 8)}`;
  expect(remoteBranches()).toContain(branch);
  const creates = fakeGhCalls().filter((args) => args[0] === "pr" && args[1] === "create");
  expect(creates).toHaveLength(prCreatesBefore + 1);
  expect(creates.at(-1)).toContain(branch);
});

test("흐름을 내보내고 다시 가져오면 꺼진 새 흐름이 된다", async ({ page }) => {
  acceptDialogs(page);
  await openWithKey(page);
  await exampleRow(page).getByRole("link", { name: EXAMPLE_V2_NAME }).click();
  await page.waitForURL(/\/flows\/edit\/\?id=/);
  const flowId = new URL(page.url()).searchParams.get("id") ?? "";

  // 편집 화면의 내보내기 단추가 가리키는 주소를 같은 세션으로 받는다
  const link = page.getByRole("link", { name: "내보내기" });
  await expect(link).toHaveAttribute("href", `/api/flows/${flowId}/export`);
  const exported = await page.request.get(`${state().baseUrl}/api/flows/${flowId}/export`);
  expect(exported.status()).toBe(200);
  const body = await exported.text();
  expect(JSON.parse(body)).toMatchObject({ format: "autoco-flow", formatVersion: 1, name: EXAMPLE_V2_NAME });

  await page.goto(`${state().baseUrl}/flows/`);
  await page.getByTestId("import-file").setInputFiles({ name: "flow.json", mimeType: "application/json", buffer: Buffer.from(body) });
  const result = page.getByTestId("import-result");
  await expect(result).toContainText(`${EXAMPLE_V2_NAME} (가져옴)`);
  await expect(result).not.toContainText("초안으로 저장");
  const row = page.getByTestId("flow-table").locator("tr", { hasText: `${EXAMPLE_V2_NAME} (가져옴)` });
  await expect(row.locator(".badge", { hasText: "가져옴" })).toBeVisible();

  // 가져온 흐름을 열면 실행 전에 읽어 보라는 표시
  await result.getByRole("link", { name: `${EXAMPLE_V2_NAME} (가져옴)` }).click();
  await page.waitForURL(/\/flows\/edit\/\?id=/);
  expect(new URL(page.url()).searchParams.get("id")).not.toBe(flowId);
  await expect(page.getByText("가져온 흐름입니다.")).toBeVisible();
  await page.getByTestId("view-detail").click();
  await expect(canvasNode(page, "implement")).toBeVisible();
  await expect(page.locator(".react-flow__edge-text").filter({ hasText: "↺ 최대 2" })).toHaveCount(3);
});
