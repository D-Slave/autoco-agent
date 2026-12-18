// 단계 블록(설계 docs/specs/2026-12-18-stage-blocks.md 5장): 새 흐름은 블록으로 시작하고, 블록을 끄고 켜서 저장한다.
import { expect, test } from "@playwright/test";
import { canvasNode, openWithKey } from "./helpers";

test("새 흐름을 단계 블록으로 만들고, 블록을 꺼서 저장하면 그래프도 바뀐다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  await openWithKey(page);
  await page.getByRole("button", { name: "새 흐름", exact: true }).click();
  await page.waitForURL(/\/flows\/edit\/\?id=/);

  // 기본: 설계(승인) → 구현(리뷰) → 테스트 → PR, 병합은 꺼짐
  const board = page.getByTestId("stage-board");
  await expect(board).toBeVisible();
  for (const id of ["design", "implement", "test", "pr"]) await expect(page.getByTestId(`stage-${id}`)).toHaveAttribute("data-enabled", "true");
  await expect(page.getByTestId("stage-merge")).toHaveAttribute("data-enabled", "false");
  await expect(page.getByTestId("stage-loops")).toContainText("반려하면 다시 설계 2회");
  await expect(page.getByTestId("stage-valid")).toBeVisible();

  // 테스트 블록을 눌러 끈다 → 꺼진 블록 목록에 보인다
  await page.getByTestId("stage-test").click();
  await page.getByTestId("stage-settings").getByLabel("테스트 블록 켜기").uncheck();
  await expect(page.getByTestId("stage-test")).toHaveAttribute("data-enabled", "false");
  await expect(page.getByTestId("stage-enable-test")).toBeVisible();
  // 병합은 꺼진 블록 목록에서 켠다
  await page.getByTestId("stage-enable-merge").click();
  await expect(page.getByTestId("stage-merge")).toHaveAttribute("data-enabled", "true");

  await page.getByRole("button", { name: "저장", exact: true }).click();
  await expect(page.getByText("저장했습니다(버전 2).")).toBeVisible();

  // 다시 열어도 블록 설정이 남고, 자세히 보기의 그래프에는 검사 노드가 없고 병합 노드가 있다
  await page.reload();
  await expect(page.getByTestId("stage-test")).toHaveAttribute("data-enabled", "false");
  await expect(page.getByTestId("stage-merge")).toHaveAttribute("data-enabled", "true");
  await page.getByTestId("view-detail").click();
  await expect(canvasNode(page, "merge")).toBeVisible();
  await expect(canvasNode(page, "check")).toHaveCount(0);
  // 고치지 않았으면 간단히 보기로 돌아갈 수 있다
  await page.getByTestId("view-simple").click();
  await expect(board).toBeVisible();

  await page.getByRole("button", { name: "지우기" }).click();
  await page.waitForURL(/\/flows\/$/);
});
