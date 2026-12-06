import { defineConfig, devices } from "@playwright/test";

// 앱은 global-setup.ts가 run.sh로 띄운다(가짜 claude·gh·codex, 로컬 bare 원격, 임시 데이터 폴더).
// 테스트들은 같은 서버·같은 가짜 세상을 공유하므로 한 번에 하나씩 돈다.
export default defineConfig({
  testDir: "./tests",
  globalSetup: "./global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    headless: true,
    viewport: { width: 1440, height: 1000 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
});
