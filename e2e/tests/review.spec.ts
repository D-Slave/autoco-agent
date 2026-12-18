// P2 PR 리뷰 반영: 예제 흐름 v2 뒤에 `github.pr_feedback`을 이어 가져온 흐름을 돌린다.
// 코드 PR이 열리면 리뷰 반영 단계가 "PR 리뷰를 기다리는 중(마지막 확인 …, 읽은 리뷰 n개)"을 보이고,
// 봇의 변경 요청은 세지 않고 쓰기 권한자의 승인을 받으면 실행이 끝난다. 확인 주기는 시험 전용 환경변수로 3초.
import { expect, test, type Page } from "@playwright/test";
import { canvasNode, forgetFakeOpenPr, openWithKey, putFakeApi, removeFakeApi, runStatus, setClaudeScenario, showNodes, state } from "./helpers";

const EXAMPLE_V2_NAME = "이슈 → 설계 → 승인 → 구현 → 리뷰 → 검사 → PR";
const FLOW_NAME = "리뷰 반영 E2E";
const REPO = "octo/hello";
const PULL = `repos/${REPO}/pulls/7`;
const PATHS = [PULL, `${PULL}/reviews`, `${PULL}/comments`, `repos/${REPO}/collaborators/alice/permission`];

interface Step {
  nodeId: string;
  status: string;
  outputs: Record<string, { headSha?: string }> | null;
}

async function steps(page: Page, runId: string): Promise<Step[]> {
  return page.evaluate(async (id) => ((await (await fetch(`/api/runs/${id}`)).json()) as { steps: Step[] }).steps, runId);
}

/** 예제 흐름 v2를 내보내 리뷰 반영 노드를 잇고 새 이름으로 가져온다. */
async function importFeedbackFlow(page: Page): Promise<void> {
  const link = page.getByTestId("flow-table").locator("tr", { hasText: EXAMPLE_V2_NAME }).getByRole("link", { name: EXAMPLE_V2_NAME }).first();
  const flowId = new URL((await link.getAttribute("href")) ?? "", state().baseUrl).searchParams.get("id") ?? "";
  const exported = await page.request.get(`${state().baseUrl}/api/flows/${flowId}/export`);
  expect(exported.status()).toBe(200);
  const flow = (await exported.json()) as { name: string; graph: { nodes: unknown[]; edges: unknown[] } };
  flow.name = FLOW_NAME;
  flow.graph.nodes.push({ id: "feedback", type: "github.pr_feedback", typeVersion: 1, params: {}, position: { x: 2100, y: 0 } });
  flow.graph.edges.push(
    { from: { node: "pr", port: "pr" }, to: { node: "feedback", port: "pr" } },
    { from: { node: "feedback", port: "feedback" }, to: { node: "implement", port: "feedback" }, loop: { maxIterations: 2 } },
  );
  await page.getByTestId("import-file").setInputFiles({ name: "flow.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(flow)) });
  await expect(page.getByTestId("import-result")).toContainText(`${FLOW_NAME} (가져옴)`);
}

test.afterAll(() => {
  for (const path of PATHS) removeFakeApi(path);
  forgetFakeOpenPr();
});

test("PR 리뷰 반영: 기다리는 중을 보이고, 봇은 무시하고 쓰기 권한자의 승인으로 끝난다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  setClaudeScenario("design-ok\nimplement-ok\nreview-approve\n");
  forgetFakeOpenPr();
  for (const path of PATHS) removeFakeApi(path);
  await openWithKey(page);
  await importFeedbackFlow(page);

  const row = page.getByTestId("flow-table").locator("tr", { hasText: `${FLOW_NAME} (가져옴)` });
  await row.getByRole("button", { name: "실행" }).click();
  const dialog = page.getByRole("dialog", { name: "실행 시작" });
  await dialog.locator("#run-input-repo").fill(REPO);
  await dialog.locator("#run-input-issue").fill("3");
  await dialog.getByRole("button", { name: "실행" }).click();
  await page.waitForURL(/\/runs\/detail\/\?id=[0-9a-f]{32}$/);
  await showNodes(page);
  const runId = new URL(page.url()).searchParams.get("id") ?? "";

  const approval = page.getByTestId("approval-box");
  await expect(approval).toBeVisible({ timeout: 30_000 });
  await approval.getByRole("button", { name: "승인" }).click();

  // 코드 PR이 열리면 그 머리 커밋으로 가짜 GitHub PR을 둔다(리뷰는 아직 없음)
  let head = "";
  await expect
    .poll(
      async () => {
        const pr = (await steps(page, runId)).find((s) => s.nodeId === "pr" && s.status === "SUCCEEDED");
        head = pr?.outputs?.pr?.headSha ?? "";
        return head;
      },
      { timeout: 90_000, intervals: [100] },
    )
    .toMatch(/^[0-9a-f]{40}$/);
  putFakeApi(PULL, { state: "open", head: { sha: head } });
  putFakeApi(`${PULL}/reviews`, []);
  putFakeApi(`${PULL}/comments`, []);

  await expect(canvasNode(page, "feedback")).toHaveAttribute("data-status", "RUNNING");
  await canvasNode(page, "feedback").click();
  const waiting = page.getByTestId("review-waiting");
  await expect(waiting).toContainText(/PR 리뷰를 기다리는 중\(마지막 확인 \d\d:\d\d, 읽은 리뷰 0개\)/);

  // 봇의 변경 요청은 세지 않는다(계속 기다림, 읽은 수만 는다)
  putFakeApi(`${PULL}/reviews`, [
    { user: { login: "helper[bot]", type: "Bot" }, state: "CHANGES_REQUESTED", body: "봇 지시", commit_id: head },
  ]);
  await expect(waiting).toContainText("읽은 리뷰 1개");
  await expect(canvasNode(page, "feedback")).toHaveAttribute("data-status", "RUNNING");

  // 쓰기 권한자의 승인 → 리뷰 반영 단계 성공, 실행 끝
  putFakeApi(`repos/${REPO}/collaborators/alice/permission`, { permission: "write" });
  putFakeApi(`${PULL}/reviews`, [
    { user: { login: "helper[bot]", type: "Bot" }, state: "CHANGES_REQUESTED", body: "봇 지시", commit_id: head },
    { user: { login: "alice", type: "User" }, state: "APPROVED", body: "", commit_id: head },
  ]);
  await expect(runStatus(page)).toHaveAttribute("data-status", "SUCCEEDED", { timeout: 30_000 });
  await expect(canvasNode(page, "feedback")).toHaveAttribute("data-status", "SUCCEEDED");
  await expect(canvasNode(page, "implement")).not.toContainText("회차 2");
});
