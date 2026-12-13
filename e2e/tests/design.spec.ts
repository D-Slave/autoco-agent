// 설계 페이지 끝까지: 파일 올리기로 스킬 추가 → 가짜 GitHub 검색으로 스킬 설치 → 새 설계에서 두 스킬을 골라 실행
// → 가짜 claude가 받은 스킬 파일에 두 스킬이 고른 순서대로 → 설계 기록에 보임. 실제 GitHub·Claude는 부르지 않는다.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { fakeClaudeCalls, openWithKey, runStatus, setClaudeScenario, state } from "./helpers";

test.describe.configure({ mode: "serial" });

const UPLOAD_NAME = "팀 문서 규칙";
const GITHUB_NAME = "API 점검";

async function openAddDialog(page: Page) {
  await page.goto(`${state().baseUrl}/design/skills/`);
  await expect(page.getByTestId("skill-table")).toBeVisible();
  await page.getByRole("button", { name: "+ 스킬 추가" }).click();
  return page.getByRole("dialog", { name: "스킬 추가" });
}

test("스킬을 올리고 GitHub에서 설치한 뒤 두 스킬로 설계하고 기록에서 본다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  await openWithKey(page);

  // 상단 메뉴 "스킬" → 스킬 목록(하위 메뉴는 스킬·기본값)
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "스킬" }).click();
  await page.waitForURL(/\/design\/skills\/$/);
  const subNav = page.getByRole("navigation", { name: "스킬 메뉴" });
  await expect(subNav.getByRole("link", { name: "스킬" })).toHaveClass(/active/);
  await expect(subNav.getByRole("link")).toHaveText(["스킬", "기본값"]);

  // 1) 파일 올리기: .md 두 개 + 받지 않는 스크립트
  let dialog = await openAddDialog(page);
  await dialog.getByTestId("upload-files").setInputFiles([
    { name: "SKILL.md", mimeType: "text/markdown", buffer: Buffer.from(`---\nname: ${UPLOAD_NAME}\ndescription: 팀 문서 규칙\n---\n# 규칙\n\n- 표로 정리한다\n`) },
    { name: "style.md", mimeType: "text/markdown", buffer: Buffer.from("# 문체\n\n짧게 쓴다\n") },
    { name: "run.sh", mimeType: "text/plain", buffer: Buffer.from("echo hi\n") },
  ]);
  await expect(dialog.getByTestId("skipped")).toContainText("run.sh");
  await dialog.getByRole("button", { name: "올리기" }).click();
  await expect(page.getByRole("status").filter({ hasText: "스킬을 추가했습니다" })).toContainText(UPLOAD_NAME);
  const table = page.getByTestId("skill-table");
  await expect(table.locator("tr", { hasText: UPLOAD_NAME })).toContainText("내 파일");

  // 2) GitHub 검색 → 미리 보기(그 커밋으로 고정, 받지 않는 파일 표시) → 설치
  dialog = await openAddDialog(page);
  await dialog.getByRole("tab", { name: "GitHub 검색" }).click();
  await dialog.getByLabel("검색어").fill("api design");
  await dialog.getByRole("button", { name: "검색" }).click();
  const results = dialog.getByTestId("github-results");
  await expect(results).toContainText("octo/skills");
  await results.getByRole("button", { name: "미리 보기" }).click();
  const preview = dialog.getByTestId("skill-preview");
  await expect(preview).toContainText(GITHUB_NAME);
  await expect(preview).toContainText("aaaaaaa");
  await expect(preview.getByTestId("skipped")).toContainText("run.sh");
  await expect(preview.getByTestId("skill-files")).toContainText("엔드포인트마다 오류 응답을 적는다");
  await dialog.getByRole("button", { name: "설치" }).click();
  await expect(page.getByRole("status").filter({ hasText: "스킬을 추가했습니다" })).toContainText(GITHUB_NAME);
  await expect(table.locator("tr", { hasText: GITHUB_NAME })).toContainText("GitHub");

  // 스킬 상세: 출처·커밋·전체 내용
  await table.getByRole("link", { name: GITHUB_NAME }).click();
  await page.waitForURL(/\/design\/skills\/detail\/\?id=[0-9a-f]{32}$/);
  await expect(page.getByTestId("skill-detail")).toContainText("octo/skills");
  await expect(page.getByTestId("skill-files")).toContainText("SKILL.md");

  // 3) 새 설계: 두 스킬을 올린 순서와 반대로(GitHub 먼저) 고른다
  setClaudeScenario("design-ok");
  const before = new Set(fakeClaudeCalls());
  await page.goto(`${state().baseUrl}/design/new/`);
  const form = page.getByTestId("new-design-form");
  await form.locator("#design-input-repo").fill("octo/hello");
  await form.locator("#design-input-issue").fill("31");
  await form.getByRole("button", { name: `${UPLOAD_NAME} 더하기` }).click();
  await form.getByRole("button", { name: `${GITHUB_NAME} 더하기` }).click();
  await form.getByRole("button", { name: `${GITHUB_NAME} 위로` }).click();
  await expect(form.getByTestId("skill-summary")).toContainText("추가 스킬 2개");
  await expect(form.getByTestId("skill-summary")).toContainText("모델 지시문");
  await form.getByRole("button", { name: "설계 시작" }).click();
  await page.waitForURL(/\/runs\/detail\/\?id=[0-9a-f]{32}$/);
  const runId = new URL(page.url()).searchParams.get("id") ?? "";
  await expect(runStatus(page)).toHaveAttribute("data-status", "WAITING_HUMAN", { timeout: 30_000 });

  // 가짜 claude가 받은 시스템 프롬프트 파일: 내장 → API 점검 → 팀 문서 규칙 → 고정 규칙(맨 끝)
  const fresh = fakeClaudeCalls().filter((dir) => !before.has(dir));
  expect(fresh).toHaveLength(1);
  const prompt = readFileSync(join(fresh[0], "system-prompt"), "utf8");
  const github = prompt.indexOf(`## 추가 지침: ${GITHUB_NAME} (출처:`);
  const upload = prompt.indexOf(`## 추가 지침: ${UPLOAD_NAME} (출처:`);
  const rules = prompt.indexOf("## 고정 규칙");
  expect(github).toBeGreaterThan(0);
  expect(upload).toBeGreaterThan(github);
  expect(rules).toBeGreaterThan(upload);
  expect(prompt).toContain("### style.md");
  expect(prompt).toContain("### refs/guide.md");
  expect(prompt).not.toContain("echo hi");

  // 4) 설계 기록(실행 탭의 두 번째 보기, 예전 주소는 그리로 간다): 제목·스킬 이름(고른 순서)·같은 설정으로 다시
  await page.goto(`${state().baseUrl}/design/runs/`);
  await page.waitForURL(/\/runs\/\?view=design$/);
  await expect(page.getByRole("navigation", { name: "실행 보기" }).getByRole("link", { name: "설계 기록" })).toHaveClass(/active/);
  const row = page.getByTestId("design-run-table").locator(`tr[data-run="${runId}"]`);
  await expect(row).toContainText("octo/hello #31");
  await expect(row).toContainText("덧셈 함수 문서화");
  await expect(row.getByTestId("design-run-skills")).toHaveText(`${GITHUB_NAME}${UPLOAD_NAME}`);
  await row.getByRole("link", { name: "같은 설정으로 다시" }).click();
  await page.waitForURL(/\/design\/new\/\?rerun=/);
  const again = page.getByTestId("new-design-form");
  await expect(again.locator("#design-input-issue")).toHaveValue("31");
  await expect(again.getByRole("button", { name: `${GITHUB_NAME} 빼기` })).toBeVisible();
  await expect(again.getByRole("button", { name: `${UPLOAD_NAME} 빼기` })).toBeVisible();
});
