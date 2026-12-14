// 시작하기(P2 설계 4장): 첫 화면의 띠 → 시작하기 화면(순서대로 일곱 칸, 실행기마다 한 칸: P3) → 레포 미리 점검(가짜 gh의 API 응답) → 완료로 바뀜.
import { expect, test } from "@playwright/test";
import { fakeGhCalls, openWithKey } from "./helpers";

test("시작하기 띠에서 시작하기 화면을 열고 레포를 미리 점검한다", async ({ page }) => {
  await openWithKey(page);
  // 화면 아래 버전(P2 태스크 4): E2E는 git 체크아웃에서 띄운다
  await expect(page.getByTestId("app-version")).toHaveText(/^autoco-agent \d+\.\d+\.\d+\S* \(개발용 git 체크아웃\)$/);

  const banner = page.getByTestId("setup-banner");
  await expect(banner).toContainText("남은 할 일");
  await banner.getByRole("link", { name: "시작하기 열기" }).click();
  await page.waitForURL(/\/setup\/$/);

  const list = page.getByTestId("setup-list");
  const cards = list.locator(":scope > li");
  await expect(cards).toHaveCount(7);
  await expect(cards.nth(0)).toHaveAttribute("data-key", "claude");
  await expect(cards.nth(1)).toHaveAttribute("data-key", "codex");
  await expect(cards.nth(1)).toContainText("Codex 설치·로그인(실행기)");
  await expect(cards.nth(6)).toHaveAttribute("data-key", "notifications");
  await expect(list.locator('[data-key="gh"]')).toHaveAttribute("data-status", "ok");
  const repoCard = list.locator('[data-key="repoCheck"]');
  await expect(repoCard).toHaveAttribute("data-status", "action");

  const before = fakeGhCalls().length;
  await repoCard.getByLabel("점검할 레포").fill("octo/hello");
  await repoCard.getByRole("button", { name: "점검" }).click();
  const result = repoCard.getByTestId("repo-check-result");
  await expect(result).toHaveAttribute("data-passed", "true");
  await expect(result.locator('[data-check="defaultBranch"]')).toContainText("main");
  await expect(result.locator('[data-check="checksConfig"]')).toHaveAttribute("data-passed", "true");
  await expect(result.locator('[data-check="label"]')).toContainText("보지 않음");
  await expect(repoCard).toHaveAttribute("data-status", "ok");
  await expect(repoCard).toContainText("octo/hello");

  // gh로 API만 읽었다(복제·쓰기 없음). 환경 점검(`gh --version`·`gh auth status`)은 캐시가 끝나면
  // 언제든 다시 돌 수 있는 읽기 전용 확인이라 빼고 본다
  const calls = fakeGhCalls()
    .slice(before)
    .filter((args) => args[0] !== "auth" && args[0] !== "--version");
  expect(calls.length).toBeGreaterThan(0);
  for (const args of calls) {
    expect(args.slice(0, 4)).toEqual(["api", "--include", "--method", "GET"]);
  }
});
