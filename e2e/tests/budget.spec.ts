// P5 비용 한도(설계 8장 E2E): 한도 창에서 실행 토큰 한도를 작게 정하고 실행하면 설계 단계가
// BUDGET_EXCEEDED로 멈추고 한도 알림이 남는다. 하루 한도에 닿아 있으면 실행 창이 막고 실행을 만들지 않는다.
import { expect, test, type Page } from "@playwright/test";
import { canvasNode, EXAMPLE_FLOW_NAME, fakeNotifications, openWithKey, runStatus, setClaudeScenario, showNodes, state } from "./helpers";

test.describe.configure({ mode: "serial" });

const LIMIT_FIELDS = ["실행 한 번 비용($)", "실행 한 번 토큰", "하루 비용($)", "하루 토큰", "한 달 비용($)", "한 달 토큰"];

/** 사용량 화면의 한도 창에서 칸을 채워 저장한다(넘기지 않은 칸은 비운다). */
async function saveLimits(page: Page, values: Record<string, string>): Promise<void> {
  await page.goto(`${state().baseUrl}/usage/`);
  await page.getByTestId("limits-edit").click();
  const dialog = page.getByRole("dialog", { name: "한도 바꾸기" });
  for (const label of LIMIT_FIELDS) await dialog.getByRole("textbox", { name: label }).fill(values[label] ?? "");
  await dialog.getByRole("button", { name: "저장" }).click();
  await expect(dialog).toHaveCount(0);
}

function openRunDialog(page: Page) {
  const row = page.getByTestId("flow-table").locator("tr", { hasText: EXAMPLE_FLOW_NAME });
  return row.getByRole("button", { name: "실행" }).click();
}

// 다른 E2E가 같은 서버를 쓰므로 한도는 매번 지운다
test.afterEach(async ({ page }) => {
  await saveLimits(page, {});
  await expect(page.getByTestId("limits-none")).toBeVisible();
});

test("실행 한 번 토큰 한도에 닿으면 도는 설계 단계를 멈추고 한도 알림 하나만 보낸다", async ({ page }) => {
  await openWithKey(page);
  await saveLimits(page, { "실행 한 번 토큰": "100" });
  await expect(page.getByTestId("limits-notes")).toContainText("실행 한 번: 토큰 100");

  // 설계 단계가 토큰을 세며 끝나지 않는 가짜 claude: 미터가 적을 때(5초마다) 한도에 닿는다
  setClaudeScenario("hang-usage");
  await page.goto(`${state().baseUrl}/flows/`);
  await openRunDialog(page);
  const dialog = page.getByRole("dialog", { name: "실행 시작" });
  await dialog.locator("#run-input-repo").fill("octo/hello");
  await dialog.locator("#run-input-issue").fill("3");
  await dialog.getByRole("button", { name: "실행" }).click();
  await page.waitForURL(/\/runs\/detail\/\?id=[0-9a-f]{32}$/);
  await showNodes(page);
  const runId = new URL(page.url()).searchParams.get("id") ?? "";

  await expect(canvasNode(page, "design")).toHaveAttribute("data-status", "FAILED", { timeout: 40_000 });
  await expect(runStatus(page)).toHaveAttribute("data-status", "FAILED");
  await expect(canvasNode(page, "approve")).toHaveAttribute("data-status", "SKIPPED");
  // 한도로 세는 토큰은 입력 + 출력 + 캐시 쓰기(200, 캐시 읽기 1,000은 뺌). 얼마까지 셌는지는 미터가 적은 때에 따라 다르고,
  // 오류 글의 값(한도에 닿은 때)과 합계 줄의 값(멈춘 뒤 마지막으로 적은 값)도 다를 수 있다
  const limitText = (await page.getByTestId("run-limit").textContent()) ?? "";
  const counted = Number(/실행 한도 토큰 ([\d,]+) \/ 100/.exec(limitText)?.[1].replaceAll(",", ""));
  expect(counted).toBeGreaterThanOrEqual(235);
  expect(counted).toBeLessThan(1000);

  await page.locator(".step-list").getByRole("button", { name: "design", exact: true }).click();
  await expect(page.getByText("비용 한도에 닿음").first()).toBeVisible();
  const breach = page.getByText(/실행 한 번 토큰 한도 100 중 \d+/).first();
  await expect(breach).toBeVisible();
  const reached = Number(/한도 100 중 ([\d,]+)/.exec((await breach.textContent()) ?? "")?.[1].replaceAll(",", ""));
  expect(reached).toBeGreaterThanOrEqual(100);
  expect(reached).toBeLessThanOrEqual(counted);

  // 실패 알림 대신 한도 알림 하나: 흐름 이름·레포·이슈 번호, 한도 글, 실행 주소
  const port = new URL(page.url()).port;
  await expect
    .poll(() => fakeNotifications().find((n) => n.title === "autoco-agent · 비용 한도에 닿음" && n.body.includes(runId)), { timeout: 15_000 })
    .toBeTruthy();
  const notice = fakeNotifications().find((n) => n.title === "autoco-agent · 비용 한도에 닿음" && n.body.includes(runId))!;
  expect(notice.body).toBe(
    `${EXAMPLE_FLOW_NAME} · octo/hello#3\n실행 한 번 토큰 한도 100 중 ${reached}\nhttp://127.0.0.1:${port}/runs/detail/?id=${runId}`,
  );
  expect(fakeNotifications().filter((n) => n.title.startsWith("autoco-agent · 실행 실패") && n.body.includes(runId))).toHaveLength(0);
});

test("하루 토큰 한도에 닿아 있으면 실행 창이 이유를 보이고 실행을 만들지 않는다", async ({ page }) => {
  await openWithKey(page);
  // 앞 시험의 설계 단계가 오늘 토큰을 이미 썼다
  await saveLimits(page, { "하루 토큰": "1" });
  const meter = page.getByTestId("meter-day-tokens");
  await expect(meter).toHaveAttribute("data-level", "over");
  await expect(meter).toContainText("한도에 닿음");
  await expect(page.getByTestId("limits-exceeded")).toContainText("하루 토큰 한도 1 중");

  const before = (await page.evaluate(async () => (await (await fetch("/api/runs")).json()).runs.length)) as number;
  await page.goto(`${state().baseUrl}/flows/`);
  await openRunDialog(page);
  const dialog = page.getByRole("dialog", { name: "실행 시작" });
  await expect(dialog.getByTestId("budget-block")).toContainText("하루 토큰 한도 1 중");
  await dialog.locator("#run-input-repo").fill("octo/hello");
  await dialog.locator("#run-input-issue").fill("3");
  await dialog.getByRole("button", { name: "실행" }).click();
  await expect(dialog.getByTestId("budget-block")).toContainText("비용 한도에 닿아 실행을 시작할 수 없습니다");
  expect(new URL(page.url()).pathname).toBe("/flows/");
  const after = (await page.evaluate(async () => (await (await fetch("/api/runs")).json()).runs.length)) as number;
  expect(after).toBe(before);

  // 한도 바꾸기 링크는 사용량 화면의 한도 칸으로 간다
  await dialog.getByRole("link", { name: "한도 바꾸기" }).click();
  await page.waitForURL(/\/usage\/?#limits$/);
  await expect(page.getByTestId("usage-limits")).toBeVisible();
});
