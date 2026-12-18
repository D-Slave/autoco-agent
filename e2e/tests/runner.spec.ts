// P3 실행기: 옛(P3 전) 흐름을 "새 노드 모양으로 바꾸기" → 실행기 노드에서 모델 고르기 → 저장 → 실행하면 그 모델로 설계한다.
// 팔레트 맨 위 "실행기"에서 끌어 놓은 실행기 노드를 AI 설계에 잇고, 그 노드에서 모델을 골라 실행하는 것도 본다. 가짜 claude·gh만 쓴다.
import { readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { canvasNode, connect, EXAMPLE_FLOW_NAME, fakeClaudeCalls, handle, openWithKey, runStatus, setClaudeScenario, showNodes, state } from "./helpers";

test.describe.configure({ mode: "serial" });

function acceptDialogs(page: Page): void {
  page.on("dialog", (dialog) => void dialog.accept());
}

interface OldGraph {
  nodes: { id: string; type: string; typeVersion: number }[];
  edges: { from: { node: string } }[];
}

/** 가장 마지막 가짜 claude 호출의 인자. */
function lastClaudeArgs(): string[] {
  const calls = fakeClaudeCalls().sort((a, b) => Number(basename(a)) - Number(basename(b)));
  const last = calls[calls.length - 1];
  return last ? readFileSync(join(last, "args"), "utf8").split("\0").slice(0, -1) : [];
}

test("옛 흐름을 실행기 노드로 바꾸고, 팔레트의 실행기 노드로 갈아 이어 고른 모델로 설계한다", async ({ page }) => {
  acceptDialogs(page);
  setClaudeScenario("design-ok");
  await openWithKey(page);

  // 예제 흐름(새 모양)을 내보내 P3 전 모양(실행기 노드 없음, AI 설계 v2)으로 바꿔 가져온다: 예제는 건드리지 않는다
  const exampleId = await page
    .getByTestId("flow-table")
    .locator("tr", { hasText: EXAMPLE_FLOW_NAME })
    .first()
    .getByRole("link", { name: EXAMPLE_FLOW_NAME })
    .getAttribute("href")
    .then((href) => new URL(href ?? "", state().baseUrl).searchParams.get("id") ?? "");
  const exported = await page.request.get(`${state().baseUrl}/api/flows/${exampleId}/export`);
  expect(exported.status()).toBe(200);
  const file = (await exported.json()) as { name: string; graph: OldGraph };
  expect(file.graph.nodes.some((n) => n.type === "runner.select")).toBe(true);
  file.name = "P3 전 흐름";
  file.graph.nodes = file.graph.nodes.filter((n) => n.type !== "runner.select");
  file.graph.edges = file.graph.edges.filter((e) => e.from.node !== "runner");
  for (const n of file.graph.nodes) if (n.type === "ai.design") n.typeVersion = 2;
  await page.getByTestId("import-file").setInputFiles({ name: "flow.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(file)) });
  const copyName = "P3 전 흐름 (가져옴)";
  await page.getByTestId("import-result").getByRole("link", { name: copyName }).click();
  await page.waitForURL(/\/flows\/edit\/\?id=/);

  // 팔레트: 실행기가 맨 위, AI 분류는 "AI 작업"
  const palette = page.getByTestId("palette");
  await expect(palette.locator("h3").first()).toHaveText("실행기");
  await expect(palette.locator("h3", { hasText: "AI 작업" })).toBeVisible();

  // 옛 AI 설계 노드 → 새 노드 모양으로 바꾸기(저장은 사람이)
  const upgrade = page.getByTestId("runner-upgrade");
  await expect(upgrade).toContainText("옛 AI 작업 노드 1개");
  await upgrade.getByRole("button", { name: "새 노드 모양으로 바꾸기" }).click();
  await expect(upgrade).toHaveCount(0);
  const runner = canvasNode(page, "runner");
  await expect(runner.getByTestId("runner-summary")).toContainText("Claude · CLI 기본 모델");
  await expect(runner.locator("[data-runner-state]")).toHaveAttribute("data-runner-state", "ok");
  await expect(page.locator(".react-flow__edge")).toHaveCount(8);

  // 팔레트에서 실행기 노드를 끌어 놓아 잇는다: 입력 하나에 연결 하나라, 바꾸기로 생긴 노드를 지운 뒤에야 이어진다
  const canvas = page.getByTestId("flow-canvas");
  const box = await canvas.boundingBox();
  if (!box) throw new Error("canvas not visible");
  await palette.locator('[data-type="runner.select"]').dragTo(canvas, { targetPosition: { x: box.width * 0.2, y: box.height * 0.85 } });
  const added = canvasNode(page, "runner-2");
  await expect(added).toBeVisible();
  await connect(page, handle(page, "runner-2", "out:runner"), handle(page, "design", "in:runner"));
  await expect(page.getByText("이 입력 포트에는 이미 연결이 있습니다")).toBeVisible();
  await runner.click();
  await page.getByRole("button", { name: "노드 지우기" }).click();
  await expect(runner).toHaveCount(0);
  await expect(page.locator(".react-flow__edge")).toHaveCount(7);
  await expect(page.getByTestId("validation")).toHaveAttribute("data-valid", "false");
  await connect(page, handle(page, "runner-2", "out:runner"), handle(page, "design", "in:runner"));
  await expect(page.locator(".react-flow__edge")).toHaveCount(8);

  // 끌어 놓은 실행기 노드에서 모델 고르기
  await added.click();
  await page.locator("#param-runner-2-model").selectOption("sonnet");
  await expect(added.getByTestId("runner-summary")).toContainText("Claude · Sonnet(최신)");
  await expect(page.getByTestId("runner-state")).toContainText("설치·로그인됨");

  await expect(page.getByTestId("validation")).toHaveAttribute("data-valid", "true");
  await page.getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("저장했습니다(버전 2).")).toBeVisible();

  // 실행: 실행기 노드가 먼저 돌고, 설계는 고른 모델로
  await page.locator(".editor-toolbar").getByRole("button", { name: "실행", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "실행 시작" });
  await dialog.locator("#run-input-repo").fill("octo/hello");
  await dialog.locator("#run-input-issue").fill("1");
  await dialog.getByRole("button", { name: "실행" }).click();
  await page.waitForURL(/\/runs\/detail\/\?id=[0-9a-f]{32}$/);
  await showNodes(page);
  await expect(canvasNode(page, "approve")).toHaveAttribute("data-status", "WAITING_HUMAN", { timeout: 30_000 });
  await expect(canvasNode(page, "runner-2")).toHaveAttribute("data-status", "SUCCEEDED");
  await expect(canvasNode(page, "design")).toHaveAttribute("data-status", "SUCCEEDED");
  const args = lastClaudeArgs();
  expect(args[args.indexOf("--model") + 1]).toBe("sonnet");

  // 정리: 반려로 끝낸다
  const approval = page.getByTestId("approval-box");
  await approval.locator("textarea").fill("시험 끝");
  await approval.getByRole("button", { name: "반려" }).click();
  await expect(runStatus(page)).toHaveAttribute("data-status", "REJECTED");
});
