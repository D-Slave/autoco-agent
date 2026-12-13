// P4 레포 등록: 레포 화면의 폴더 고르기로 내 컴퓨터의 레포 폴더를 등록하고(origin에서 owner/name), 점검하면 아직 push하지 않은
// 로컬 .autoco-agent.yml이 기본 브랜치와 다르다고 보인다. 실행 창의 레포 칸은 등록한 레포를 목록으로 보인다.
// 서버의 HOME은 시험 폴더(global-setup의 user-home)이고, 로컬 폴더는 git 없이 파일로만 만든다.
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { EXAMPLE_FLOW_NAME, openWithKey, state } from "./helpers";

test.describe.configure({ mode: "serial" });

const LOCAL_CONFIG = "version: 1\nchecks:\n  - name: lint\n    run: echo lint\n";

function makeLocalRepo(): string {
  const folder = join(state().userHome, "code", "hello");
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(join(folder, ".git"), { recursive: true });
  writeFileSync(join(folder, ".git", "config"), `[core]\n\tbare = false\n[remote "origin"]\n\turl = file://${state().remotes}/octo/hello.git\n`);
  writeFileSync(join(folder, ".git", "HEAD"), "ref: refs/heads/feature\n");
  writeFileSync(join(folder, ".autoco-agent.yml"), LOCAL_CONFIG);
  return folder;
}

test("레포 화면에서 폴더를 골라 등록하고, 점검하고, 실행 창에서 목록으로 고른다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  const folder = makeLocalRepo();
  await openWithKey(page);

  // 위 메뉴 "레포"(맨 앞) → 왼쪽 레포 목록의 "+ 레포 추가"(레포 관리 화면에서 추가 창이 열린다)
  const nav = page.getByRole("navigation", { name: "주 메뉴" });
  await expect(nav.getByRole("link").first()).toHaveText("레포");
  await nav.getByRole("link", { name: "레포" }).click();
  await page.getByTestId("repo-side").getByRole("link", { name: "+ 레포 추가" }).click();
  await page.waitForURL(/\/repos\/manage\/\?add=1$/);

  // 레포 추가 → 홈(~)에서 code → hello(git) 고르기 → origin의 레포·브랜치 → 등록
  const dialog = page.getByRole("dialog", { name: "레포 추가" });
  const picker = dialog.getByTestId("folder-picker");
  await expect(picker.getByTestId("folder-current")).toHaveText("~");
  await picker.getByRole("button", { name: "📁 code" }).click();
  await expect(picker.getByTestId("folder-current")).toHaveText("~/code");
  const row = picker.locator('[data-folder="hello"]');
  await expect(row).toContainText("git");
  await row.getByRole("button", { name: "고르기" }).click();
  const found = dialog.getByTestId("repo-inspect");
  await expect(found).toContainText("octo/hello");
  await expect(found).toContainText("지금 브랜치 feature");
  await found.getByRole("button", { name: "이 레포 등록" }).click();
  await expect(dialog).toHaveCount(0);
  const repoRow = page.getByTestId("repo-table").locator('tr[data-repo="octo/hello"]');
  await expect(repoRow).toContainText(folder);

  // 점검: GitHub(가짜 gh)는 통과, 로컬 검사 설정은 기본 브랜치와 달라 "확인"
  await repoRow.getByRole("button", { name: "점검" }).click();
  const result = page.getByTestId("repo-check-result");
  await expect(result).toHaveAttribute("data-passed", "true");
  const local = result.locator('[data-check="localChecksConfig"]');
  await expect(local).toHaveAttribute("data-state", "differs");
  await expect(local).toContainText("기본 브랜치와 다릅니다");
  await expect(repoRow).toContainText("쓸 수 있음");

  // 실행 창의 레포 칸: 등록한 레포가 목록에 있고, 목록에 없는 레포를 넣으면 등록을 권한다
  await page.goto(`${state().baseUrl}/flows/`);
  await page.getByTestId("flow-table").locator("tr", { hasText: EXAMPLE_FLOW_NAME }).getByRole("button", { name: "실행" }).click();
  const run = page.getByRole("dialog", { name: "실행 시작" });
  const input = run.locator("#run-input-repo");
  await expect(input).toHaveAttribute("list", "run-input-repo-repos");
  await expect(run.locator('#run-input-repo-repos option[value="octo/hello"]')).toHaveCount(1);
  await input.fill("octo/hello");
  await expect(run.getByTestId("run-input-repo-register")).toHaveCount(0);
  await input.fill("octo/not-registered");
  await expect(run.getByTestId("run-input-repo-register")).toContainText("등록하지 않은 레포입니다");
  await run.getByRole("button", { name: "닫기" }).click();

  // 목록에서 지운다(다른 시험의 시작하기 상태를 그대로 두도록). 로컬 폴더는 그대로
  await page.goto(`${state().baseUrl}/repos/manage/`);
  await page.getByTestId("repo-table").locator('tr[data-repo="octo/hello"]').getByRole("button", { name: "지우기" }).click();
  await expect(page.locator('tr[data-repo="octo/hello"]')).toHaveCount(0);
});
