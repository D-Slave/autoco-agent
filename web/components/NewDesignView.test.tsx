import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NewDesignView } from "@/components/NewDesignView";
import type { Flow, NodeTypesResponse } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";
import { BUILTIN, makeSkill } from "@/test/fixtures";
import nodeTypes from "@/test/nodeTypes.json";

const push = vi.hoisted(() => vi.fn());

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  usePathname: () => "/design/new/",
}));

afterEach(cleanup);
beforeEach(() => push.mockReset());

const FLOW_ID = "f".repeat(32);
const RUN_ID = "e".repeat(32);
const A = makeSkill({ name: "API 점검" });
const B = makeSkill({ name: "문서 규칙", sourceKind: "GITHUB", source: { repo: "o/r", commitSha: "1234567890abc" } });
const GONE = "9".repeat(32);

function flow(designParams: Record<string, unknown>): Flow {
  return {
    id: FLOW_ID,
    name: "예제: 이슈 → 설계 → 승인 → 설계 PR",
    version: 3,
    graph: {
      nodes: [
        { id: "trigger", type: "trigger.manual", typeVersion: 1, params: {}, position: { x: 0, y: 0 } },
        { id: "design", type: "ai.design", typeVersion: 2, params: designParams, position: { x: 1, y: 0 } },
      ],
      edges: [],
    },
    validation: { valid: true, issues: [] },
    createdAt: null,
    updatedAt: null,
  };
}

function routes(extra: Record<string, unknown> = {}) {
  return {
    "GET /api/node-types": nodeTypes as unknown as NodeTypesResponse,
    "GET /api/flows": { flows: [{ id: FLOW_ID, name: "예제", version: 3, nodeCount: 2, valid: true, createdAt: null, updatedAt: null }] },
    [`GET /api/flows/${FLOW_ID}`]: flow({ extraInstructions: "흐름의 지시" }),
    "GET /api/design/settings": { flowId: null, runner: "claude", model: "sonnet", skills: [A.id], language: "ko", docPath: "docs/agent/issue-{number}.md", version: 1 },
    "GET /api/skills": { skills: [BUILTIN, A, B] },
    ...extra,
  };
}

describe("NewDesignView", () => {
  it("기본값으로 채우고, 고른 순서대로 스킬을 담아 설계를 시작한다", async () => {
    const { wrapper, calls } = fakeApi(
      routes({ "POST /api/design/runs": { status: 201, body: { id: RUN_ID } } }),
    );
    render(<NewDesignView rerunId={null} />, { wrapper });
    const form = await screen.findByTestId("new-design-form");
    expect((within(form).getByLabelText("모델") as HTMLInputElement).value).toBe("sonnet");
    expect((within(form).getByLabelText("추가 지시") as HTMLTextAreaElement).value).toBe("흐름의 지시");
    fireEvent.change(within(form).getByLabelText("레포"), { target: { value: "octo/hello" } });
    fireEvent.change(within(form).getByLabelText(/이슈 번호/), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("button", { name: "문서 규칙 더하기" }));
    fireEvent.click(screen.getByRole("button", { name: "문서 규칙 위로" }));
    fireEvent.click(screen.getByRole("button", { name: "설계 시작" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/runs/detail/?id=${RUN_ID}`));
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({
      flowId: FLOW_ID,
      repo: "octo/hello",
      issue: 12,
      design: { runner: "claude", model: "sonnet", skills: [B.id, A.id], language: "ko", extraInstructions: "흐름의 지시" },
    });
  });

  it("이슈 화면에서 연 설계: 레포·이슈를 고정해 보이고, 시작하면 그 이슈 화면으로 간다", async () => {
    const REPO_ID = "a".repeat(32);
    const { wrapper, calls } = fakeApi(routes({ "POST /api/design/runs": { status: 201, body: { id: RUN_ID } } }));
    render(<NewDesignView rerunId={null} fixed={{ repoId: REPO_ID, repo: "octo/hello", issue: 5 }} />, { wrapper });
    const form = await screen.findByTestId("new-design-form");
    expect(within(form).getByTestId("design-fixed-issue").textContent).toBe("octo/hello #5");
    expect(within(form).queryByLabelText("레포")).toBeNull();
    expect(screen.queryByRole("heading", { name: "새 설계" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "설계 시작" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/repos/issue/?id=${REPO_ID}&n=5&run=${RUN_ID}`));
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.body).toMatchObject({ flowId: FLOW_ID, repo: "octo/hello", issue: 5 });
  });

  it("Codex와 외부 스킬을 함께 고르면 경고한다", async () => {
    const { wrapper } = fakeApi(routes());
    render(<NewDesignView rerunId={null} />, { wrapper });
    await screen.findByTestId("new-design-form");
    fireEvent.change(screen.getByLabelText("실행기"), { target: { value: "1" } });
    expect(screen.queryByTestId("codex-warning")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "문서 규칙 더하기" }));
    expect(screen.getByTestId("codex-warning")).toBeTruthy();
  });

  it("같은 설정으로 다시: 실행 사본의 값으로 채우고 지워진 스킬은 빼고 알린다", async () => {
    const run = {
      id: RUN_ID,
      flowId: FLOW_ID,
      inputs: { repo: "octo/hello", issue: 7 },
      graph: flow({ runner: "codex", model: "o3", skills: [GONE, B.id], language: "en", extraInstructions: "지난 지시" }).graph,
    };
    const { wrapper } = fakeApi(routes({ [`GET /api/runs/${RUN_ID}`]: run }));
    render(<NewDesignView rerunId={RUN_ID} />, { wrapper });
    const form = await screen.findByTestId("new-design-form");
    expect(screen.getByText(/1개는 지금 지워졌거나 꺼져/)).toBeTruthy();
    expect((within(form).getByLabelText("모델") as HTMLInputElement).value).toBe("o3");
    expect((within(form).getByLabelText(/이슈 번호/) as HTMLInputElement).value).toBe("7");
    expect((within(form).getByLabelText("추가 지시") as HTMLTextAreaElement).value).toBe("지난 지시");
    expect(screen.getByRole("button", { name: "문서 규칙 빼기" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "API 점검 빼기" })).toBeNull();
  });

  it("서버가 스킬을 쓸 수 없다고 하면 몇 번째인지 알린다", async () => {
    const { wrapper } = fakeApi(
      routes({
        "POST /api/design/runs": {
          status: 422,
          body: { error: { code: "SKILL_UNAVAILABLE", message: "x", nodeId: "design", index: 0, reason: "DISABLED" } },
        },
      }),
    );
    render(<NewDesignView rerunId={null} />, { wrapper });
    await screen.findByTestId("new-design-form");
    fireEvent.change(screen.getByLabelText(/이슈 번호/), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "설계 시작" }));
    expect((await screen.findByRole("alert")).textContent).toContain("1번째 스킬이 꺼져 있습니다");
  });
});
