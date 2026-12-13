// 앱에 저장하는 검사 설정: 레포 관리에서 레포의 "검사 설정"을 열면 package.json 스크립트로 만든 초안이 채워지고,
// 형식이 틀리면 이유를 보이고, 저장하면 레포에 "앱 검사 설정" 표시와 점검의 검사 설정 줄이 통과로 바뀐다.
import { expect, test } from "@playwright/test";
import { openWithKey, putFakeApi, removeFakeApi, state } from "./helpers";

const CONTENTS = "repos/octo/hello/contents";

function file(text: string) {
  return { type: "file", size: text.length, encoding: "base64", content: Buffer.from(text).toString("base64") };
}

test("레포 관리에서 검사 설정을 앱에 저장한다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  putFakeApi(CONTENTS, [{ name: "package.json" }, { name: "pnpm-lock.yaml" }]);
  putFakeApi(`${CONTENTS}/package.json`, file(JSON.stringify({ scripts: { lint: "eslint .", test: "vitest" } })));
  try {
    await openWithKey(page);
    await page.goto(`${state().baseUrl}/repos/manage/`);
    const table = page.getByTestId("repo-table");
    await expect(table.or(page.getByText("등록한 레포가 없습니다. 레포 추가로 시작하세요."))).toBeVisible();
    if ((await table.locator('tr[data-repo="octo/hello"]').count()) === 0) {
      await page.getByRole("button", { name: "+ 레포 추가" }).click();
      const add = page.getByRole("dialog", { name: "레포 추가" });
      await add.getByRole("tab", { name: "owner/name" }).click();
      await add.locator("#repo-add-name").fill("octo/hello");
      await add.getByRole("button", { name: "등록" }).click();
    }
    const row = table.locator('tr[data-repo="octo/hello"]');
    await row.getByTestId("checks-config-open").click();
    const dialog = page.getByRole("dialog", { name: /검사 설정/ });
    const input = dialog.getByLabel("검사 설정");
    await expect(input).toHaveValue(/pnpm install --frozen-lockfile/);
    await expect(input).toHaveValue(/pnpm run lint/);

    // 틀린 형식은 저장하지 않고 이유를 보인다
    await input.fill("version: 1\nchecks: []\n");
    await dialog.getByRole("button", { name: "저장" }).click();
    await expect(dialog.getByText(/검사 설정 형식이 맞지 않습니다: checks/)).toBeVisible();

    await input.fill("version: 1\nchecks:\n  - name: 린트\n    run: pnpm run lint\n");
    await dialog.getByRole("button", { name: "저장" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText("octo/hello 검사 설정을 저장했습니다(setup 0개, checks 1개).")).toBeVisible();
    await expect(row.getByText("앱 검사 설정")).toBeVisible();

    // 다시 열면 저장한 글, 지우기
    await row.getByTestId("checks-config-open").click();
    await expect(input).toHaveValue(/name: 린트/);
    await dialog.getByRole("button", { name: "지우기" }).click();
    await expect(row.getByText("앱 검사 설정")).toHaveCount(0);
  } finally {
    removeFakeApi(CONTENTS);
    removeFakeApi(`${CONTENTS}/package.json`);
  }
  await page.goto(`${state().baseUrl}/repos/manage/`);
  await page.getByTestId("repo-table").locator('tr[data-repo="octo/hello"]').getByRole("button", { name: "지우기" }).click();
  await expect(page.locator('tr[data-repo="octo/hello"]')).toHaveCount(0);
});
