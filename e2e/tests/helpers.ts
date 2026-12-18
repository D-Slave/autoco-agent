import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { request as httpRequest } from "node:http";
import { join } from "node:path";
import { expect, type Locator, type Page } from "@playwright/test";
import type { E2EState } from "../global-setup";

export const EXAMPLE_FLOW_NAME = "이슈 → 설계 → 승인 → 설계 PR";

let cached: E2EState | null = null;

export function state(): E2EState {
  if (cached) return cached;
  const path = process.env.AUTOCO_E2E_STATE;
  if (!path) throw new Error("AUTOCO_E2E_STATE not set (global setup did not run)");
  cached = JSON.parse(readFileSync(path, "utf8")) as E2EState;
  return cached;
}

/** 가짜 claude 시나리오를 바꾼다(다음 claude 호출부터). 여러 줄이면 k번째 호출이 k번째 줄이라, 호출 세기를 처음부터 다시 한다. */
export function setClaudeScenario(name: string): void {
  rmSync(join(state().fakeBin, "claude-turns"), { recursive: true, force: true });
  writeFileSync(join(state().fakeBin, "scenario"), name);
}

/** 가짜 gh가 기억하는 열린 PR을 잊게 한다(가짜 gh는 브랜치를 가리지 않고 마지막에 연 PR을 `pr list`로 돌려준다). */
export function forgetFakeOpenPr(): void {
  rmSync(join(state().fakeBin, "pr-open"), { force: true });
}

/** 터미널에 찍힌 열쇠 주소를 연다 → 세션이 생기고 주소에서 #key가 사라진다. 그다음 흐름 목록으로 간다(첫 화면은 레포). */
export async function openWithKey(page: Page): Promise<void> {
  await page.goto(state().keyUrl);
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("");
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "흐름" }).click();
  await expect(page.getByTestId("flow-table")).toBeVisible();
}

/** 실행 상세·흐름 편집이 단계 블록(간단히)으로 열렸으면 자세히(노드 그래프)로 바꾼다. 블록으로 못 나타내는 그래프면 그대로. */
export async function showNodes(page: Page): Promise<void> {
  const toDetail = page.getByTestId("view-detail");
  const canvas = page.getByTestId("flow-canvas");
  await expect(toDetail.or(canvas).first()).toBeVisible();
  if (await toDetail.isVisible()) await toDetail.click();
  await expect(canvas).toBeVisible();
}

export function canvasNode(page: Page, nodeId: string): Locator {
  return page.locator(`[data-testid="canvas-node"][data-node="${nodeId}"]`);
}

export function handle(page: Page, nodeId: string, handleId: string): Locator {
  return page.locator(`.react-flow__handle[data-nodeid="${nodeId}"][data-handleid="${handleId}"]`);
}

/** React Flow 포트 끌어 잇기(마우스로). */
export async function connect(page: Page, from: Locator, to: Locator): Promise<void> {
  const a = await from.boundingBox();
  const b = await to.boundingBox();
  if (!a || !b) throw new Error("handle not visible");
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
  await page.mouse.down();
  await page.mouse.move(a.x + 40, a.y + 20, { steps: 5 });
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 10 });
  // 끄는 동안 캔버스가 가장자리에서 저절로 움직일 수 있다(autoPan): 대상 위치를 다시 재서 맞춘다
  for (let i = 0; i < 3; i += 1) {
    const now = await to.boundingBox();
    if (!now) break;
    await page.mouse.move(now.x + now.width / 2, now.y + now.height / 2, { steps: 2 });
  }
  await page.mouse.up();
}

/** 실행 상세 화면 머리의 실행 상태 배지. */
export function runStatus(page: Page): Locator {
  return page.locator(".run-detail .page-head [data-status]").first();
}

/** 가짜 gh 호출 기록(인자 목록). */
export function fakeGhCalls(): string[][] {
  const folder = join(state().fakeBin, "calls");
  if (!existsSync(folder)) return [];
  return readdirSync(folder)
    .sort((x, y) => Number(x) - Number(y))
    .map((name) => join(folder, name))
    .filter((dir) => !existsSync(join(dir, "cwd"))) // cwd가 있으면 가짜 claude 호출
    .map((dir) => readFileSync(join(dir, "args"), "utf8").split("\0").slice(0, -1));
}

/** 가짜 osascript·notify-send가 받은 데스크톱 알림(인자 목록의 끝 둘이 제목·본문). */
export function fakeNotifications(): { title: string; body: string }[] {
  const folder = join(state().fakeBin, "notify");
  if (!existsSync(folder)) return [];
  return readdirSync(folder)
    .sort((x, y) => Number(x) - Number(y))
    // 가짜가 아직 쓰는 중인 호출(폴더만 있고 args가 없음)은 세지 않는다
    .filter((name) => existsSync(join(folder, name, "args")))
    .map((name) => readFileSync(join(folder, name, "args"), "utf8").split("\0").slice(0, -1))
    .map((args) => ({ title: args[args.length - 2] ?? "", body: args[args.length - 1] ?? "" }));
}

/** 가짜 claude 호출 폴더 목록. */
export function fakeClaudeCalls(): string[] {
  const folder = join(state().fakeBin, "calls");
  if (!existsSync(folder)) return [];
  return readdirSync(folder)
    .map((name) => join(folder, name))
    .filter((dir) => existsSync(join(dir, "cwd")));
}

export function remoteBranches(): string[] {
  const remote = join(state().remotes, "octo", "hello.git");
  return execFileSync("git", ["--git-dir", remote, "for-each-ref", "--format=%(refname:short)", "refs/heads"], {
    encoding: "utf8",
  })
    .split("\n")
    .filter(Boolean);
}

export interface RawResponse {
  status: number;
  body: string;
  headers: Record<string, string | string[] | undefined>;
}

/** 브라우저를 거치지 않는 HTTP 요청(Host 헤더를 마음대로 바꿀 수 있다). */
export function rawRequest(
  method: string,
  path: string,
  headers: Record<string, string>,
  body?: string,
): Promise<RawResponse> {
  return new Promise((resolve, reject) => {
    const req = httpRequest(
      { host: "127.0.0.1", port: state().port, method, path, headers, setHost: false },
      (res) => {
        let data = "";
        res.setEncoding("utf8");
        res.on("data", (chunk: string) => (data += chunk));
        res.on("end", () => resolve({ status: res.statusCode ?? 0, body: data, headers: res.headers }));
      },
    );
    req.on("error", reject);
    if (body !== undefined) req.write(body);
    req.end();
  });
}

/** 가짜 gh의 `gh api <path>` 응답을 둔다(tests/fakes/github.py `put`과 같은 파일 모양). */
export function putFakeApi(path: string, body: unknown): void {
  const folder = join(state().fakeBin, "api");
  mkdirSync(folder, { recursive: true });
  const text = `HTTP/2.0 200 OK\nContent-Type: application/json; charset=utf-8\n\n${JSON.stringify(body, null, 2)}\n`;
  writeFileSync(join(folder, path.split("?")[0].replaceAll("/", "__")), text);
}

export function removeFakeApi(path: string): void {
  rmSync(join(state().fakeBin, "api", path.split("?")[0].replaceAll("/", "__")), { force: true });
}
