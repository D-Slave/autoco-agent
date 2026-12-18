// P4 스킬 노드: 팔레트의 스킬 노드를 실행기와 AI 설계 사이에 끼우고 스킬을 고르면, 설계가 그 스킬을 붙여 돈다.
// 그 단계에 쓸 수 없는 스킬을 고르면 저장 검사가 줄을 빨갛게 하고 이유를 보인다. 속성에 스킬을 둔 P4 전 흐름은
// "새 노드 모양으로 바꾸기"로 스킬 노드 줄이 되고 같은 스킬로 돈다. 가짜 claude·gh만 쓴다.
import { readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { canvasNode, connect, EXAMPLE_FLOW_NAME, fakeClaudeCalls, handle, openWithKey, runStatus, setClaudeScenario, showNodes, state } from "./helpers";

test.describe.configure({ mode: "serial" });

const DESIGN_SKILL = "E2E 문서 양식";
const IMPLEMENT_SKILL = "E2E 구현 규칙";

interface FlowFile {
  name: string;
  graph: { nodes: { id: string; type: string }[]; edges: { from: { node: string }; to: { node: string; port: string } }[] };
}

/** 화면 세션으로 스킬을 올린다(스킬 화면의 올리기와 같은 API). */
async function uploadSkill(page: Page, name: string, stages: string[]): Promise<string> {
  const base = state().baseUrl;
  const csrf = ((await (await page.request.get(`${base}/api/csrf`)).json()) as { csrfToken: string }).csrfToken;
  const response = await page.request.post(`${base}/api/skills/upload`, {
    headers: { "X-CSRF-Token": csrf, Origin: new URL(base).origin },
    data: { files: [{ path: "SKILL.md", content: `---\nname: ${name}\ndescription: ${name}\n---\n# ${name}\n\n- 규칙 하나\n` }], stages },
  });
  expect(response.status()).toBe(201);
  return ((await response.json()) as { skill: { id: string } }).skill.id;
}

/** 가장 마지막 가짜 claude 호출의 시스템 프롬프트. */
function lastSystemPrompt(): string {
  const calls = fakeClaudeCalls().sort((a, b) => Number(basename(a)) - Number(basename(b)));
  const last = calls[calls.length - 1];
  return last ? readFileSync(join(last, "system-prompt"), "utf8") : "";
}

test("팔레트의 스킬 노드를 실행기와 AI 설계 사이에 끼우면 설계가 그 스킬을 붙인다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  setClaudeScenario("design-ok");
  await openWithKey(page);
  const designSkill = await uploadSkill(page, DESIGN_SKILL, ["design"]);
  await uploadSkill(page, IMPLEMENT_SKILL, ["implement"]);

  // 예제를 내보내 실행기 → 설계 연결만 뺀 사본으로 가져온다(예제는 건드리지 않는다)
  await page.reload();
  const exampleId = await page
    .getByTestId("flow-table")
    .locator("tr", { hasText: EXAMPLE_FLOW_NAME })
    .first()
    .getByRole("link", { name: EXAMPLE_FLOW_NAME })
    .getAttribute("href")
    .then((href) => new URL(href ?? "", state().baseUrl).searchParams.get("id") ?? "");
  const exported = await page.request.get(`${state().baseUrl}/api/flows/${exampleId}/export`);
  const file = (await exported.json()) as FlowFile;
  file.name = "스킬 줄 흐름";
  file.graph.edges = file.graph.edges.filter((e) => !(e.from.node === "runner" && e.to.node === "design"));
  await page.getByTestId("import-file").setInputFiles({ name: "flow.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(file)) });
  await page.getByTestId("import-result").getByRole("link", { name: "스킬 줄 흐름 (가져옴)" }).click();
  await page.waitForURL(/\/flows\/edit\/\?id=/);

  // 팔레트: 스킬 묶음은 실행기 바로 아래
  const palette = page.getByTestId("palette");
  await expect(palette.locator("h3").nth(1)).toHaveText("스킬");
  await expect(page.getByTestId("runner-upgrade")).toHaveCount(0); // 예제는 새 모양

  // 스킬 노드를 끌어 놓고 실행기 → 스킬 → AI 설계로 잇는다
  const canvas = page.getByTestId("flow-canvas");
  const box = await canvas.boundingBox();
  if (!box) throw new Error("canvas not visible");
  await palette.locator('[data-type="skill.attach"]').dragTo(canvas, { targetPosition: { x: box.width * 0.45, y: box.height * 0.85 } });
  const skill = canvasNode(page, "skill");
  await expect(skill.getByTestId("skill-summary")).toContainText("스킬을 고르세요");
  await connect(page, handle(page, "runner", "out:runner"), handle(page, "skill", "in:runner"));
  await connect(page, handle(page, "skill", "out:runner"), handle(page, "design", "in:runner"));
  await expect(page.locator(".react-flow__edge")).toHaveCount(9);

  // 스킬 고르기: 구현용 스킬이면 설계 단계에서 쓸 수 없다고 보이고, 저장 검사가 그 줄을 빨갛게
  await skill.click();
  const select = page.locator("#param-skill-skills-select");
  await select.selectOption({ label: `${IMPLEMENT_SKILL} · 구현` });
  await expect(page.getByTestId("param-skill-skills-stages").locator('[data-stage="design"]')).toHaveAttribute("data-ok", "false");
  await expect(page.getByTestId("validation")).toContainText("이 단계에 쓰는 스킬이 아닙니다");
  await expect(page.locator(".react-flow__edge.edge-bad")).toHaveCount(1);

  // 설계용 스킬로 바꾸면 검증 통과, 캔버스에 스킬 이름과 설계 노드의 스킬 수
  await skill.click();
  await select.selectOption(designSkill);
  await expect(page.getByTestId("param-skill-skills-stages").locator('[data-stage="design"]')).toHaveAttribute("data-ok", "true");
  await expect(skill.getByTestId("skill-summary")).toContainText(DESIGN_SKILL);
  await expect(canvasNode(page, "design").getByTestId("skill-count")).toHaveText("스킬 1");
  await expect(page.getByTestId("validation")).toHaveAttribute("data-valid", "true");
  await page.getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("저장했습니다(버전 2).")).toBeVisible();

  // 실행: 스킬 노드가 성공하고 설계의 시스템 프롬프트에 그 스킬이 붙는다
  await page.locator(".editor-toolbar").getByRole("button", { name: "실행", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "실행 시작" });
  await dialog.locator("#run-input-repo").fill("octo/hello");
  await dialog.locator("#run-input-issue").fill("1");
  await dialog.getByRole("button", { name: "실행" }).click();
  await page.waitForURL(/\/runs\/detail\/\?id=[0-9a-f]{32}$/);
  await showNodes(page);
  await expect(canvasNode(page, "approve")).toHaveAttribute("data-status", "WAITING_HUMAN", { timeout: 30_000 });
  await expect(canvasNode(page, "skill")).toHaveAttribute("data-status", "SUCCEEDED");
  expect(lastSystemPrompt()).toContain(`## 추가 지침: ${DESIGN_SKILL}`);

  const approval = page.getByTestId("approval-box");
  await approval.locator("textarea").fill("시험 끝");
  await approval.getByRole("button", { name: "반려" }).click();
  await expect(runStatus(page)).toHaveAttribute("data-status", "REJECTED");
});

test("P4 전 흐름(속성에 스킬)을 새 노드 모양으로 바꾸면 스킬 노드 줄이 생기고 같은 스킬로 설계한다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  setClaudeScenario("design-ok");
  await openWithKey(page);

  // 예제를 내보내 AI 설계만 옛 버전(v4, 속성에 스킬 칸)으로 바꾸고, 앞 시험에서 올린 설계 스킬을 이름·출처로 붙여 가져온다
  const exampleId = await page
    .getByTestId("flow-table")
    .locator("tr", { hasText: EXAMPLE_FLOW_NAME })
    .first()
    .getByRole("link", { name: EXAMPLE_FLOW_NAME })
    .getAttribute("href")
    .then((href) => new URL(href ?? "", state().baseUrl).searchParams.get("id") ?? "");
  const exported = await page.request.get(`${state().baseUrl}/api/flows/${exampleId}/export`);
  const file = (await exported.json()) as FlowFile & {
    graph: { nodes: { id: string; type: string; typeVersion: number; params: Record<string, unknown> }[] };
    skills: Record<string, { name: string; sourceKind: string }[]>;
  };
  file.name = "P4 전 흐름";
  for (const n of file.graph.nodes) if (n.type === "ai.design") n.typeVersion = 4;
  file.skills = { design: [{ name: DESIGN_SKILL, sourceKind: "UPLOAD" }] };
  await page.getByTestId("import-file").setInputFiles({ name: "flow.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(file)) });
  await expect(page.getByTestId("import-result")).not.toContainText("내 스킬에서 찾지 못해");
  await page.getByTestId("import-result").getByRole("link", { name: "P4 전 흐름 (가져옴)" }).click();
  await page.waitForURL(/\/flows\/edit\/\?id=/);

  // 옛 노드는 속성에서 스킬을 받는다: 바꾸면 실행기 → 스킬 → AI 설계 줄이 된다
  const upgrade = page.getByTestId("runner-upgrade");
  await expect(upgrade).toContainText("옛 AI 작업 노드 1개");
  await expect(page.locator(".react-flow__edge")).toHaveCount(8);
  await upgrade.getByRole("button", { name: "새 노드 모양으로 바꾸기" }).click();
  await expect(upgrade).toHaveCount(0);
  const skill = canvasNode(page, "skill");
  await expect(skill.getByTestId("skill-summary")).toContainText(DESIGN_SKILL);
  await expect(canvasNode(page, "design").getByTestId("skill-count")).toHaveText("스킬 1");
  await expect(page.locator(".react-flow__edge")).toHaveCount(9);
  await expect(page.getByTestId("validation")).toHaveAttribute("data-valid", "true");
  await page.getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("저장했습니다(버전 2).")).toBeVisible();

  // 실행 결과는 바꾸기 전과 같다: 설계의 시스템 프롬프트에 그 스킬이 붙는다
  await page.locator(".editor-toolbar").getByRole("button", { name: "실행", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "실행 시작" });
  await dialog.locator("#run-input-repo").fill("octo/hello");
  await dialog.locator("#run-input-issue").fill("1");
  await dialog.getByRole("button", { name: "실행" }).click();
  await page.waitForURL(/\/runs\/detail\/\?id=[0-9a-f]{32}$/);
  await showNodes(page);
  await expect(canvasNode(page, "approve")).toHaveAttribute("data-status", "WAITING_HUMAN", { timeout: 30_000 });
  await expect(canvasNode(page, "skill")).toHaveAttribute("data-status", "SUCCEEDED");
  expect(lastSystemPrompt()).toContain(`## 추가 지침: ${DESIGN_SKILL}`);

  const approval = page.getByTestId("approval-box");
  await approval.locator("textarea").fill("시험 끝");
  await approval.getByRole("button", { name: "반려" }).click();
  await expect(runStatus(page)).toHaveAttribute("data-status", "REJECTED");
});

test("AI 설계 노드 속성에서 스킬을 붙이면 실행기와 설계 사이에 스킬 노드가 끼워지고, 빼면 다시 바로 잇는다", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  await openWithKey(page);
  await page
    .getByTestId("flow-table")
    .locator("tr", { hasText: EXAMPLE_FLOW_NAME })
    .first()
    .getByRole("link", { name: EXAMPLE_FLOW_NAME })
    .click();
  await page.waitForURL(/\/flows\/edit\/\?id=/);
  await page.getByTestId("view-detail").click();
  await expect(canvasNode(page, "design")).toBeVisible();
  const edges = page.locator(".react-flow__edge");
  await expect(edges).not.toHaveCount(0);
  const before = await edges.count();

  await canvasNode(page, "design").click();
  const chain = page.getByTestId("chain-skills");
  await expect(chain).toContainText("붙은 스킬이 없습니다");
  // 설계 단계에 쓸 수 있는 스킬만 고를 수 있다(구현용은 목록에 없다)
  const select = chain.getByLabel("붙일 스킬");
  await expect(select.locator("option", { hasText: IMPLEMENT_SKILL })).toHaveCount(0);
  await select.selectOption({ label: DESIGN_SKILL });
  await chain.getByTestId("chain-skill-attach").click();

  await expect(chain.getByRole("button", { name: `${DESIGN_SKILL} 빼기` })).toBeVisible();
  await expect(canvasNode(page, "design").getByTestId("skill-count")).toHaveText("스킬 1");
  await expect(canvasNode(page, "skill").getByTestId("skill-summary")).toContainText(DESIGN_SKILL);
  await expect(edges).toHaveCount(before + 1);
  await expect(page.getByTestId("validation")).toHaveAttribute("data-valid", "true");

  await chain.getByRole("button", { name: `${DESIGN_SKILL} 빼기` }).click();
  await expect(chain).toContainText("붙은 스킬이 없습니다");
  await expect(canvasNode(page, "skill")).toHaveCount(0);
  await expect(edges).toHaveCount(before);
});
