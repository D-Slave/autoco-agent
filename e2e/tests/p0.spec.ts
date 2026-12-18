// P0 끝까지: 열쇠 주소 → 흐름 편집 → 실행(승인 → 설계 PR) · 반려 · 취소 → 환경 점검, 그리고 로컬 보안 검사.
// 가짜 claude·gh·codex와 로컬 bare 원격만 쓴다(global-setup.ts). 실제 Claude·GitHub는 부르지 않는다.
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { canvasNode, connect, EXAMPLE_FLOW_NAME, fakeClaudeCalls, fakeGhCalls, fakeNotifications, handle, openWithKey, rawRequest, remoteBranches, runStatus, setClaudeScenario, showNodes, state } from "./helpers";

test.describe.configure({ mode: "serial" });

/** 확인 창(window.confirm, beforeunload)은 모두 "예". */
function acceptDialogs(page: Page): void {
  page.on("dialog", (dialog) => void dialog.accept());
}

async function startExampleRun(page: Page, issue: number): Promise<string> {
  await page.goto(`${state().baseUrl}/flows/`);
  const row = page.getByTestId("flow-table").locator("tr", { hasText: EXAMPLE_FLOW_NAME });
  await row.getByRole("button", { name: "실행" }).click();
  const dialog = page.getByRole("dialog", { name: "실행 시작" });
  await dialog.locator("#run-input-repo").fill("octo/hello");
  await dialog.locator("#run-input-issue").fill(String(issue));
  await dialog.getByRole("button", { name: "실행" }).click();
  await page.waitForURL(/\/runs\/detail\/\?id=[0-9a-f]{32}$/);
  await showNodes(page);
  return new URL(page.url()).searchParams.get("id") ?? "";
}

test("열쇠 주소로 세션을 열고 예제 흐름을 편집·저장한다", async ({ page, context }) => {
  acceptDialogs(page);
  await openWithKey(page);

  // 세션 쿠키는 HttpOnly·SameSite=Strict, 주소에는 열쇠가 남지 않는다
  const cookies = await context.cookies();
  const session = cookies.find((c) => c.name === "autoco_session");
  expect(session?.httpOnly).toBe(true);
  expect(session?.sameSite).toBe("Strict");
  expect(page.url()).not.toContain("key=");

  // 흐름 목록에 예제 흐름
  const row = page.getByTestId("flow-table").locator("tr", { hasText: EXAMPLE_FLOW_NAME });
  await expect(row).toBeVisible();
  await expect(row.locator(".badge")).toHaveText("통과");

  await row.getByRole("link", { name: EXAMPLE_FLOW_NAME }).click();
  await page.waitForURL(/\/flows\/edit\/\?id=/);
  // 예제는 단계 블록으로 열린다(설계 → PR). 노드 그래프는 자세히 보기에서
  await expect(page.getByTestId("stage-board")).toBeVisible();
  await page.getByTestId("view-detail").click();
  await expect(canvasNode(page, "pr")).toBeVisible();
  await expect(page.locator(".editor-toolbar")).toContainText("버전 1");
  // 처음 열면 흐름 전체가 캔버스 안에 보인다(노드 일부만 재고 최대로 확대된 채 열리면 안 된다)
  await expect
    .poll(async () => {
      const canvasBox = await page.getByTestId("flow-canvas").boundingBox();
      const boxes = await page.locator('[data-testid="canvas-node"]').evaluateAll((els) =>
        els.map((el) => el.getBoundingClientRect()).map((r) => ({ x: r.x, y: r.y, right: r.right, bottom: r.bottom })),
      );
      if (!canvasBox || boxes.length === 0) return false;
      return boxes.every((b) => b.x >= canvasBox.x && b.y >= canvasBox.y && b.right <= canvasBox.x + canvasBox.width && b.bottom <= canvasBox.y + canvasBox.height);
    })
    .toBe(true);

  // 팔레트에서 레포 가져오기 노드를 캔버스 빈 곳으로 끌어 놓는다
  const canvas = page.getByTestId("flow-canvas");
  const box = await canvas.boundingBox();
  if (!box) throw new Error("canvas not visible");
  await page
    .getByTestId("palette")
    .locator('[data-type="github.clone"]')
    .dragTo(canvas, { targetPosition: { x: box.width * 0.4, y: box.height * 0.7 } });
  await expect(canvasNode(page, "clone-2")).toBeVisible();
  await expect(page.locator(".editor-toolbar .badge")).toHaveText("저장 안 됨");

  // 맞는 연결: 시작(이슈) → 새 레포 가져오기 노드(이슈)
  await connect(page, handle(page, "trigger", "out:issue"), handle(page, "clone-2", "in:issue"));
  await expect(page.locator(".react-flow__edge").filter({ has: page.locator("path") })).toHaveCount(9);

  // 틀린 연결: 레포 출력 → 승인의 설계 입력 → 막고 이유를 보인다
  await connect(page, handle(page, "clone-2", "out:repo"), handle(page, "approve", "in:spec"));
  await expect(page.getByText("포트 타입이 다릅니다: 레포 → 설계")).toBeVisible();
  await expect(page.locator(".react-flow__edge")).toHaveCount(9);

  // 속성 고치기: AI 설계의 추가 지시
  await canvasNode(page, "design").click();
  const extra = page.locator("#param-design-extraInstructions");
  await extra.fill("README만 고치는 작은 설계로");
  await expect(page.getByTestId("validation")).toHaveAttribute("data-valid", "true");

  // 저장 → 버전 2
  await page.getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("저장했습니다(버전 2).")).toBeVisible();
  await expect(page.locator(".editor-toolbar")).toContainText("버전 2");

  // 저장하지 않은 변경은 새로 고침으로 버린다(새 노드를 지우고 → 새로 고침 → 다시 있다)
  await canvasNode(page, "clone-2").click();
  await page.getByRole("button", { name: "노드 지우기" }).click();
  await expect(canvasNode(page, "clone-2")).toHaveCount(0);
  await page.reload();
  await expect(canvasNode(page, "clone-2")).toBeVisible();
  await expect(page.locator(".editor-toolbar")).toContainText("버전 2");
  await canvasNode(page, "design").click();
  await expect(page.locator("#param-design-extraInstructions")).toHaveValue("README만 고치는 작은 설계로");

  // 예제 흐름 모양으로 되돌려 저장(버전 3): 아래 실행들이 원래 6단계(실행기 포함)로 돈다
  await canvasNode(page, "clone-2").click();
  await page.getByRole("button", { name: "노드 지우기" }).click();
  await page.getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("저장했습니다(버전 3).")).toBeVisible();
});

test("실행 → 설계(SSE 실시간) → 승인 → 설계 PR까지 성공", async ({ page }) => {
  acceptDialogs(page);
  setClaudeScenario("design-slow");
  await openWithKey(page);
  const runId = await startExampleRun(page, 1);
  expect(runId).toMatch(/^[0-9a-f]{32}$/);

  // 이 화면을 다시 불러오지 않고 SSE만으로 바뀌는지 보려고 표시를 남긴다
  await page.evaluate(() => ((window as unknown as { __e2eMarker: string }).__e2eMarker = "same-page"));
  await expect(page.getByTestId("stream-status")).toHaveText(/실시간|끝남/);

  await expect(canvasNode(page, "design")).toHaveAttribute("data-status", "RUNNING", { timeout: 30_000 });
  await expect(canvasNode(page, "clone")).toHaveAttribute("data-status", "SUCCEEDED");
  await expect(canvasNode(page, "approve")).toHaveAttribute("data-status", "WAITING_HUMAN", { timeout: 30_000 });
  await expect(canvasNode(page, "design")).toHaveAttribute("data-status", "SUCCEEDED");
  await expect(runStatus(page)).toHaveAttribute("data-status", "WAITING_HUMAN");

  // 승인 대기 데스크톱 알림(P2): 흐름 이름·레포·이슈 번호·이 컴퓨터의 실행 주소만, 이슈 제목은 넣지 않는다
  await expect
    .poll(() => fakeNotifications().find((n) => n.title === "autoco-agent · 승인 대기" && n.body.includes(runId)), { timeout: 15_000 })
    .toBeTruthy();
  const notice = fakeNotifications().find((n) => n.body.includes(runId) && n.title === "autoco-agent · 승인 대기")!;
  expect(notice.body).toBe(`${EXAMPLE_FLOW_NAME} · octo/hello#1\nhttp://127.0.0.1:${new URL(page.url()).port}/runs/detail/?id=${runId}`);
  expect(notice.body).not.toContain("문서화");
  await expect(page).toHaveTitle(/^\(\d+\) /, { timeout: 20_000 }); // 탭 제목은 15초마다 다시 센다

  const approval = page.getByTestId("approval-box");
  await approval.locator("textarea").fill("좋아요, 진행하세요");
  await approval.getByRole("button", { name: "승인" }).click();

  await expect(canvasNode(page, "pr")).toHaveAttribute("data-status", "SUCCEEDED", { timeout: 30_000 });
  await expect(runStatus(page)).toHaveAttribute("data-status", "SUCCEEDED");
  await expect(page.getByTestId("stream-status")).toHaveText("끝남");
  expect(await page.evaluate(() => (window as unknown as { __e2eMarker?: string }).__e2eMarker)).toBe("same-page");

  // 설계 PR 단계 결과(가짜 gh가 준 주소)와 승인 메모
  await page.locator(".step-list").getByRole("button", { name: "pr", exact: true }).click();
  await expect(page.getByText("https://github.com/octo/hello/pull/7")).toBeVisible();

  // 가짜 원격(bare 레포)에 설계 브랜치가 push됐다
  expect(remoteBranches()).toContain(`autoco-agent/issue-1-${runId.slice(0, 8)}`);
  const run = await page.evaluate(async (id) => (await fetch(`/api/runs/${id}`)).json(), runId);
  const approve = run.steps.find((s: { nodeId: string }) => s.nodeId === "approve");
  expect(approve.decision).toBe("approved");
  expect(approve.decisionNote).toBe("좋아요, 진행하세요");

  // 실행 합계(P2): 설계 단계 하나(가짜 claude: 입력 100·출력 50·$0.01), 승인 대기 시간도 센다
  await expect(page.getByTestId("run-totals")).toContainText("토큰 150");
  await expect(page.getByTestId("run-totals")).toContainText("$0.01");
  expect(run.usage).toMatchObject({ inputTokens: 100, outputTokens: 50, costUsd: 0.01, costComplete: true, modelSteps: 1 });
  expect(run.waitingMs).toBeGreaterThan(0);

  await page.getByRole("link", { name: "실행", exact: true }).click();
  const row = page.getByTestId("run-table").locator(`tr[data-run="${runId}"]`);
  await expect(row.getByTestId("run-tokens")).toHaveText("150");
  await expect(row.getByTestId("run-cost")).toHaveText("$0.01");

  await page.getByRole("link", { name: "사용량", exact: true }).first().click();
  await expect(page.getByTestId("usage-totals")).toBeVisible();
  await expect(page.getByTestId("usage-chart").locator(".usage-bar")).toHaveCount(30);
  // 날짜는 화면 시간대로 묶는다(P5). 새 데이터 폴더라 미터 전 실행 안내는 없다
  const zone = await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone);
  await expect(page.getByText(`날짜는 ${zone} 시간 기준`)).toBeVisible();
  await expect(page.getByTestId("usage-legacy")).toHaveCount(0);
  await expect(page.getByTestId("usage-node-types")).toContainText("ai.design");
  // 실행기·모델별(P3): 예제의 실행기 노드는 Claude, 모델은 CLI 기본
  await expect(page.getByTestId("usage-runners").locator('tr[data-runner="claude"]')).toContainText("CLI 기본 모델");
});

test("반려하면 실행은 REJECTED로 끝난다", async ({ page }) => {
  acceptDialogs(page);
  setClaudeScenario("design-ok");
  await openWithKey(page);
  await startExampleRun(page, 1);

  await expect(canvasNode(page, "approve")).toHaveAttribute("data-status", "WAITING_HUMAN", { timeout: 30_000 });
  const approval = page.getByTestId("approval-box");
  await approval.locator("textarea").fill("범위가 너무 큽니다");
  await approval.getByRole("button", { name: "반려" }).click();

  await expect(runStatus(page)).toHaveAttribute("data-status", "REJECTED");
  await expect(canvasNode(page, "approve")).toHaveAttribute("data-status", "REJECTED");
  await expect(canvasNode(page, "pr")).toHaveAttribute("data-status", "SKIPPED");
  await expect(page.getByTestId("stream-status")).toHaveText("끝남");
});

test("AI 설계 중 취소하면 CANCELLED, 가짜 claude 프로세스 트리도 끝난다", async ({ page }) => {
  acceptDialogs(page);
  setClaudeScenario("hang");
  const before = new Set(fakeClaudeCalls());
  try {
    await openWithKey(page);
    await startExampleRun(page, 1);
    await expect(canvasNode(page, "design")).toHaveAttribute("data-status", "RUNNING", { timeout: 30_000 });

    // 가짜 claude가 손자 프로세스(sleep <표식>)를 띄울 때까지 기다린다. 설계는 샌드박스 안이라(Linux는 프로세스 번호를
    // 따로 매김) 번호가 아니라 표식으로 찾는다
    let marker = "";
    await expect
      .poll(() => {
        const call = fakeClaudeCalls().find((dir) => !before.has(dir));
        if (!call) return "";
        try {
          marker = readFileSync(`${call}/child.marker`, "utf8").trim();
        } catch {
          marker = "";
        }
        return marker;
      })
      .not.toBe("");
    const running = () => spawnSync("pgrep", ["-f", `^sleep ${marker}$`]).status === 0;
    expect(running()).toBe(true);

    await page.getByRole("button", { name: "취소", exact: true }).click();
    await expect(runStatus(page)).toHaveAttribute("data-status", "CANCELLED", { timeout: 30_000 });
    await expect(canvasNode(page, "design")).toHaveAttribute("data-status", "CANCELLED");
    await expect(canvasNode(page, "approve")).not.toHaveAttribute("data-status", "WAITING_HUMAN");

    await expect.poll(() => (running() ? "alive" : "gone")).toBe("gone");
  } finally {
    setClaudeScenario("design-slow");
  }
});

test("환경 점검 화면", async ({ page }) => {
  await openWithKey(page);
  await page.getByRole("link", { name: "환경 점검" }).click();
  await page.waitForURL(/\/environment\/?$/);
  const table = page.getByTestId("tool-table");
  await expect(table.locator('tr[data-tool="claude"]')).toContainText("9.9.9 (Claude Code fake)");
  await expect(table.locator('tr[data-tool="claude"] [data-testid="tool-outdated"]')).toHaveText("최신");
  await expect(table.locator('tr[data-tool="claude"]')).not.toHaveClass(/row-bad/);
  await expect(table.locator('tr[data-tool="gh"]')).toContainText("gh version 0.0.0-fake");
  await expect(table.locator('tr[data-tool="gh"]')).toContainText("로그인됨");
  await expect(table.locator('tr[data-tool="codex"]')).toContainText("codex-cli 0.0.0-fake");
  await expect(table.locator('tr[data-tool="git"]')).toBeVisible();
  await expect(page.getByText(state().home)).toBeVisible();
});

test("로컬 보안: 틀린 Host는 403, CSRF 없는 쓰기는 403", async () => {
  const { port, key } = state();
  const origin = `http://127.0.0.1:${port}`;

  // DNS 리바인딩: 다른 Host는 정적 화면·API 모두 403
  for (const path of ["/", "/api/csrf", "/api/health"]) {
    const response = await rawRequest("GET", path, { Host: `evil.example:${port}` });
    expect(response.status, path).toBe(403);
    if (path.startsWith("/api")) expect(JSON.parse(response.body).error.code).toBe("FORBIDDEN_HOST");
  }

  // 세션을 받고
  const body = JSON.stringify({ key });
  const login = await rawRequest(
    "POST",
    "/api/session",
    { Host: `127.0.0.1:${port}`, Origin: origin, "Content-Type": "application/json", "Content-Length": String(Buffer.byteLength(body)) },
    body,
  );
  expect(login.status).toBe(200);
  const setCookie = login.headers["set-cookie"];
  const cookie = (Array.isArray(setCookie) ? setCookie[0] : (setCookie ?? "")).split(";")[0];
  expect(cookie).toMatch(/^autoco_session=/);
  const csrf = JSON.parse(login.body).csrfToken as string;

  // 세션 + Origin은 있지만 CSRF 헤더가 없는 쓰기 → 403
  const flow = JSON.stringify({ name: "csrf 없이" });
  const headers = {
    Host: `127.0.0.1:${port}`,
    Origin: origin,
    Cookie: cookie,
    "Content-Type": "application/json",
    "Content-Length": String(Buffer.byteLength(flow)),
  };
  const noCsrf = await rawRequest("POST", "/api/flows", headers, flow);
  expect(noCsrf.status).toBe(403);
  expect(JSON.parse(noCsrf.body).error.code).toBe("CSRF_INVALID");

  // 틀린 CSRF도 403, 다른 Origin도 403
  const wrongCsrf = await rawRequest("POST", "/api/flows", { ...headers, "X-CSRF-Token": "x".repeat(43) }, flow);
  expect(wrongCsrf.status).toBe(403);
  const wrongOrigin = await rawRequest("POST", "/api/flows", { ...headers, Origin: "http://evil.example", "X-CSRF-Token": csrf }, flow);
  expect(wrongOrigin.status).toBe(403);
  expect(JSON.parse(wrongOrigin.body).error.code).toBe("FORBIDDEN_ORIGIN");

  // 맞는 CSRF면 통과(검사가 실제로 무엇을 막는지 확인)
  const ok = await rawRequest("POST", "/api/flows", { ...headers, "X-CSRF-Token": csrf }, flow);
  expect(ok.status).toBe(201);
  const created = JSON.parse(ok.body) as { id: string };
  const del = await rawRequest("DELETE", `/api/flows/${created.id}`, { Host: `127.0.0.1:${port}`, Origin: origin, Cookie: cookie, "X-CSRF-Token": csrf });
  expect(del.status).toBe(204);
});

test("가짜 gh·claude만 불렸다(실제 GitHub·Claude 호출 없음)", async () => {
  const { path, fakeBin } = state();
  // PATH의 gh·claude·codex는 가짜뿐(global-setup이 띄우기 전에도 확인했다)
  expect(path.split(":")[0]).toBe(fakeBin);
  const gh = fakeGhCalls();
  const ghCommands = gh.map((args) => args.slice(0, 2).join(" "));
  expect(ghCommands).toContain("auth token");
  expect(ghCommands).toContain("issue view");
  expect(ghCommands).toContain("pr create");
  // PR은 가짜 원격 레포(octo/hello)로만
  for (const args of gh.filter((a) => a[0] === "pr" || a[0] === "issue")) {
    expect(args[args.indexOf("--repo") + 1]).toBe("octo/hello");
  }
  expect(fakeClaudeCalls().length).toBeGreaterThanOrEqual(3);
});

test("서버 로그에 처리 안 된 오류가 없다", async () => {
  const log = readFileSync(state().log, "utf8");
  expect(log).not.toContain("Traceback");
  expect(log).not.toContain("never retrieved");
});
