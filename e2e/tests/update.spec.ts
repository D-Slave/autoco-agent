// 업데이트 안내(P2 설계 6.3): git 체크아웃이라 꺼져 있음 → 환경 점검에서 켬 → 가짜 gh의 최신 릴리스 → 화면 위 띠 → 닫기.
import { expect, test } from "@playwright/test";
import { openWithKey } from "./helpers";

test("업데이트 확인을 켜면 새 버전 띠가 보이고 그 버전에 대해 닫을 수 있다", async ({ page }) => {
  await openWithKey(page);
  await page.getByRole("link", { name: "환경 점검" }).click();
  await page.waitForURL(/\/environment\/?$/);
  const section = page.getByTestId("update-section");
  const toggle = section.getByRole("checkbox");
  await expect(toggle).not.toBeChecked();
  await expect(section).toContainText("개발용 git 체크아웃");

  await toggle.click();
  await expect(toggle).toBeChecked();
  // 켜면 서버가 곧 확인한다(기다리지 않는 백그라운드). 새로 고쳐 띠를 본다
  const banner = page.getByTestId("update-banner");
  await expect(async () => {
    await page.reload();
    await expect(banner).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 30_000 });
  await expect(banner).toContainText("새 버전 99.0.0");
  await expect(banner.getByRole("link", { name: "릴리스 노트" })).toHaveAttribute(
    "href",
    "https://github.com/D-Slave/autoco-agent/releases/tag/v99.0.0",
  );
  await expect(page.getByTestId("update-section")).toContainText("99.0.0");

  await banner.getByRole("button", { name: "닫기" }).click();
  await expect(banner).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("update-section")).toContainText("99.0.0");
  await expect(page.getByTestId("update-banner")).toHaveCount(0);

  // 뒤 테스트에 영향이 없게 끈다
  await page.getByTestId("update-section").getByRole("checkbox").click();
  await expect(page.getByTestId("update-section").getByRole("checkbox")).not.toBeChecked();
});
