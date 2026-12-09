// P1 화면(설계 10장): 변경·diff, 리뷰 지적, 검사 결과, 샌드박스·폴러, 글 목록 칸, 가져오기, 스킬 신뢰, 반려 되돌림.

import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApprovalBox } from "@/components/ApprovalBox";
import { PollerSection, SandboxSection } from "@/components/EnvironmentView";
import { FlowList } from "@/components/FlowList";
import { ChangeView, CheckResults, FeedbackView, PrView } from "@/components/RunValues";
import { SkillDetailView } from "@/components/SkillDetailView";
import { StringListField } from "@/components/StringListField";
import type { Flow, SkillDetail, Step } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";
import { makeSkill } from "@/test/fixtures";
import nodeTypes from "@/test/nodeTypesP1.json";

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
  usePathname: () => "/",
}));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
beforeEach(() => push.mockReset());

const RUN = "r".repeat(32);
const STEP = "s".repeat(32);
const SHA_A = "a".repeat(40);
const SHA_B = "b".repeat(40);

const CHANGE = {
  repo: "octo/hello",
  branch: "autoco-agent/issue-1-abcdef12",
  baseBranch: "main",
  baseSha: SHA_A,
  headSha: SHA_B,
  files: [
    { path: "src/app.py", added: 12, removed: 3, status: "modified" },
    { path: ".github/workflows/ci.yml", added: 1, removed: 0, status: "modified" },
  ],
  truncatedFiles: 0,
  sensitive: true,
  sensitivePaths: [".github/workflows/ci.yml"],
  summary: "<img src=x onerror=alert(1)> 덧셈 함수를 고쳤다",
  checks: { checkedSha: SHA_B, passed: true, results: [{ name: "테스트", passed: true, durationMs: 8200 }] },
};

describe("변경(change)과 diff", () => {
  it("파일·민감 경로·요약·검사를 텍스트로 보이고, 누르면 diff를 읽는다", async () => {
    const diffUrl = `/api/runs/${RUN}/steps/${STEP}/diff?path=${encodeURIComponent("src/app.py")}`;
    const { wrapper, calls } = fakeApi({
      [`GET ${diffUrl}`]: { path: "src/app.py", diff: "@@ -1 +1 @@\n-old\n+<script>x()</script>\n same\n", truncated: false },
    });
    const { container } = render(<ChangeView value={CHANGE} step={{ runId: RUN, stepId: STEP, workDirRemoved: false }} />, { wrapper });

    expect(screen.getByTestId("sensitive-change").textContent).toContain(".github/workflows/ci.yml");
    expect(screen.getByText(/덧셈 함수를 고쳤다/).textContent).toContain("<img src=x onerror=alert(1)>");
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByTestId("change-checks").textContent).toContain("테스트 통과");

    const row = screen.getByTestId("change-files").querySelector('[data-file="src/app.py"]') as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "diff" }));
    const diff = await screen.findByTestId("diff-text");
    expect(calls.map((c) => c.url)).toContain(diffUrl);
    expect(diff.textContent).toContain("+<script>x()</script>");
    expect(container.querySelector("script")).toBeNull();
    expect(diff.querySelector(".diff-add")?.textContent).toBe("+<script>x()</script>\n");
    expect(diff.querySelector(".diff-del")?.textContent).toBe("-old\n");
  });

  it("작업 폴더를 지웠으면 diff 단추가 없고, 서버가 410이면 안내한다", async () => {
    const { wrapper } = fakeApi({});
    render(<ChangeView value={CHANGE} step={{ runId: RUN, stepId: STEP, workDirRemoved: true }} />, { wrapper });
    expect(screen.queryByRole("button", { name: "diff" })).toBeNull();
    expect(screen.getByText("작업 폴더를 지워 diff는 볼 수 없습니다.")).toBeTruthy();
    cleanup();

    const gone = fakeApi({
      [`GET /api/runs/${RUN}/steps/${STEP}/diff`]: { status: 410, body: { error: { code: "WORKDIR_REMOVED", message: "작업 폴더를 이미 지워 볼 수 없습니다" } } },
    });
    render(<ChangeView value={CHANGE} step={{ runId: RUN, stepId: STEP, workDirRemoved: false }} />, { wrapper: gone.wrapper });
    fireEvent.click(screen.getAllByRole("button", { name: "diff" })[0]);
    expect(await screen.findByText("작업 폴더를 지워 diff를 볼 수 없습니다.")).toBeTruthy();
  });
});

describe("리뷰 지적·검사 결과·PR", () => {
  it("지적은 심각도·경로·줄·내용을 텍스트로", () => {
    render(
      <FeedbackView
        value={{
          source: "review",
          summary: "테스트가 없다",
          iteration: 1,
          items: [
            { path: "src/app.py", line: 42, severity: "blocker", text: "<b>경계값</b> 테스트를 추가하세요" },
            { path: null, line: null, severity: "minor", text: "이름" },
          ],
        }}
      />,
    );
    const view = screen.getByTestId("feedback-view");
    expect(view.textContent).toContain("리뷰");
    expect(view.textContent).toContain("되돌림 1번째");
    const blocker = view.querySelector('[data-severity="blocker"]') as HTMLElement;
    expect(blocker.textContent).toContain("막음");
    expect(blocker.textContent).toContain("src/app.py:42");
    expect(blocker.textContent).toContain("<b>경계값</b>");
    expect(blocker.querySelector("b")).toBeNull();
  });

  it("GitHub 리뷰 지적은 출처와 글쓴이를 보인다", () => {
    render(
      <FeedbackView
        value={{
          source: "github",
          summary: "PR #7 리뷰 지적 1개(alice)",
          iteration: 0,
          items: [{ path: "a.py", line: 3, severity: null, author: "alice", text: "이름을 바꾸세요" }],
        }}
      />,
    );
    const view = screen.getByTestId("feedback-view");
    expect(view.textContent).toContain("GitHub 리뷰");
    expect(view.querySelector("li")?.textContent).toContain("a.py:3 alice");
  });

  it("검사 결과는 서버에서 읽어 명령별 통과·실패와 출력 끝을 보인다", async () => {
    const { wrapper } = fakeApi({
      [`GET /api/runs/${RUN}/steps/${STEP}/checks`]: {
        results: [
          { name: "설치", phase: "setup", passed: true, exitCode: 0, timedOut: false, durationMs: 1200, outputTail: "done" },
          { name: "테스트", phase: "check", passed: false, exitCode: 1, timedOut: false, durationMs: 8200, outputTail: "FAILED test_add" },
        ],
      },
    });
    render(<CheckResults runId={RUN} stepId={STEP} />, { wrapper });
    const list = await screen.findByTestId("check-results");
    const failed = list.querySelector('[data-passed="false"]') as HTMLElement;
    expect(failed.textContent).toContain("종료 코드 1");
    expect(failed.textContent).toContain("FAILED test_add");
    expect((failed.querySelector("details") as HTMLDetailsElement).open).toBe(true);
    expect((list.querySelector('[data-passed="true"] details') as HTMLDetailsElement).open).toBe(false);
  });

  it("PR v3는 CI·병합 상태를 보이고 https가 아닌 주소는 링크로 만들지 않는다", () => {
    render(
      <PrView
        value={{
          url: "javascript:alert(1)",
          number: 7,
          branch: "b",
          headSha: SHA_B,
          ci: { checkedSha: SHA_B, passed: false, checks: [{ name: "build", conclusion: "failure" }] },
          merged: false,
        }}
      />,
    );
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByTestId("pr-ci").textContent).toContain("build(failure)");
  });
});

describe("환경 점검: 샌드박스·폴러", () => {
  it("샌드박스를 못 쓰면 시험 결과와 안내를 보인다", () => {
    render(
      <SandboxSection
        sandbox={{
          kind: "bubblewrap",
          available: false,
          version: "0.9.0",
          checkedAt: "2026-12-07T09:00:00Z",
          checks: [
            { name: "secretRead", passed: true },
            { name: "network", passed: false },
          ],
          hint: "AppArmor가 막습니다. README \"Linux 샌드박스\"를 보세요",
        }}
      />,
    );
    const section = screen.getByTestId("sandbox");
    expect(section.dataset.available).toBe("false");
    expect(section.textContent).toContain("bubblewrap(Linux)");
    expect(section.querySelector('[data-check="network"]')?.textContent).toContain("실패");
    expect(section.textContent).toContain("AppArmor가 막습니다");
  });

  it("폴러는 켜진 흐름·마지막 확인·한도 대기를 보인다", () => {
    render(<PollerSection poller={{ activeFlows: 2, lastPollAt: null, rateLimitedUntil: "2026-12-07T10:00:00Z" }} />);
    const section = screen.getByTestId("poller");
    expect(section.textContent).toContain("2개");
    expect(section.textContent).toContain("아직 없음");
    expect(section.textContent).toContain("호출 한도");
  });
});

describe("글 목록 칸", () => {
  function Harness({ onChange }: { onChange: (v: string[]) => void }) {
    const [value, setValue] = useState<string[]>(["build"]);
    return (
      <StringListField
        field={{ name: "ignore", title: "무시할 검사", maxItems: 2, itemMaxLength: 5 }}
        value={value}
        idPrefix="ignore"
        onChange={(next) => {
          setValue(next);
          onChange(next);
        }}
      />
    );
  }

  it("빈 글·겹치는 글·긴 글은 더하지 않고, 상한에 닿으면 막는다", () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    const input = screen.getByLabelText("무시할 검사에 더할 글") as HTMLInputElement;
    const add = screen.getByRole("button", { name: "더하기" }) as HTMLButtonElement;
    fireEvent.change(input, { target: { value: "build" } });
    expect(add.disabled).toBe(true);
    fireEvent.change(input, { target: { value: "toolong" } });
    expect(screen.getByText("5자까지입니다")).toBeTruthy();
    fireEvent.change(input, { target: { value: " lint " } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).toHaveBeenLastCalledWith(["build", "lint"]);
    expect(input.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "build 빼기" }));
    expect(onChange).toHaveBeenLastCalledWith(["lint"]);
  });
});

function importedFlow(valid: boolean): Flow {
  return {
    id: "f".repeat(32),
    name: "설계 흐름 (가져옴)",
    version: 1,
    graph: { nodes: [], edges: [] },
    validation: { valid, issues: [] },
    createdAt: null,
    updatedAt: null,
    active: false,
    imported: true,
    trigger: "trigger.manual",
  };
}

describe("흐름 가져오기", () => {
  it("파일 글을 그대로 보내고, 빠진 스킬과 초안 여부를 알린다", async () => {
    const { wrapper, calls } = fakeApi({
      "GET /api/flows": { flows: [] },
      "GET /api/node-types": nodeTypes,
      "POST /api/flows/import": { status: 201, body: { flow: importedFlow(false), unmatchedSkills: [{ nodeId: "design", name: "API 점검" }] } },
    });
    render(<FlowList />, { wrapper });
    const file = new File(['{"format":"autoco-flow"}'], "x.autoco-flow.json", { type: "application/json" });
    fireEvent.change(screen.getByTestId("import-file"), { target: { files: [file] } });
    const result = await screen.findByTestId("import-result");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ format: "autoco-flow" });
    expect(result.textContent).toContain("API 점검(design)");
    expect(result.textContent).toContain("초안으로 저장했습니다");
    expect(within(result).getByRole("link").getAttribute("href")).toBe(`/flows/edit/?id=${"f".repeat(32)}`);
  });

  it("형식이 틀리면 틀린 칸을, 너무 크면 보내지 않고 알린다", async () => {
    const { wrapper, calls } = fakeApi({
      "GET /api/flows": { flows: [] },
      "GET /api/node-types": nodeTypes,
      "POST /api/flows/import": {
        status: 422,
        body: { error: { code: "IMPORT_INVALID", message: "autoco-agent 흐름 파일이 아니거나 모양이 틀렸습니다", fields: ["formatVersion"] } },
      },
    });
    render(<FlowList />, { wrapper });
    fireEvent.change(screen.getByTestId("import-file"), { target: { files: [new File(["not json"], "x.json")] } });
    expect(await screen.findByText(/모양이 틀렸습니다: formatVersion/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toBe("not json");

    const big = new File(["a".repeat(256 * 1024 + 1)], "big.json");
    fireEvent.change(screen.getByTestId("import-file"), { target: { files: [big] } });
    expect(await screen.findByText("가져올 파일이 너무 큽니다(256KB까지)")).toBeTruthy();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });
});

describe("스킬 신뢰", () => {
  const external: SkillDetail = {
    ...makeSkill({ sourceKind: "GITHUB", source: { repo: "o/r", path: "SKILL.md", commitSha: SHA_A }, stages: ["implement", "review"] }),
    files: [],
  };

  it("외부 스킬은 경고를 확인해야 구현 단계 신뢰를 켠다", async () => {
    const path = `/api/skills/${external.id}`;
    const { wrapper, calls } = fakeApi({
      [`GET ${path}`]: external,
      [`PATCH ${path}`]: (body: unknown) => ({ ...external, trustedStages: (body as { trustedStages: string[] }).trustedStages, version: 2 }),
    });
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    render(<SkillDetailView id={external.id} />, { wrapper });
    const section = await screen.findByTestId("trust-section");
    const box = within(section).getByRole("checkbox", { name: "구현 단계에 써도 됩니다" }) as HTMLInputElement;
    expect(within(section).queryByText(/리뷰 단계/)).toBeNull();

    fireEvent.click(box);
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);

    fireEvent.click(box);
    await waitFor(() => expect(box.checked).toBe(true));
    expect(confirm.mock.calls[1][0]).toContain("명령을 실행합니다");
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ version: 1, trustedStages: ["implement"] });
  });

  it("직접 올린 스킬은 신뢰 확인이 필요 없다고만 보인다", async () => {
    const mine: SkillDetail = { ...makeSkill({ stages: ["implement"] }), files: [] };
    const { wrapper } = fakeApi({ [`GET /api/skills/${mine.id}`]: mine });
    render(<SkillDetailView id={mine.id} />, { wrapper });
    const section = await screen.findByTestId("trust-section");
    expect(within(section).queryByRole("checkbox")).toBeNull();
    expect(section.textContent).toContain("신뢰 확인 없이");
  });
});

describe("승인 v2", () => {
  const waiting: Step = {
    id: STEP,
    nodeId: "ask",
    nodeType: "human.approval",
    typeVersion: 2,
    iteration: 0,
    status: "WAITING_HUMAN",
    attempt: 1,
    errorCode: null,
    errorMessage: null,
    outputs: null,
    usage: null,
    waitMessage: null,
    decision: null,
    decisionNote: null,
    startedAt: null,
    finishedAt: null,
  };

  it("무엇을 승인하는지 보이고, 반려가 되돌림이면 그렇게 묻는다", async () => {
    const { wrapper, calls } = fakeApi({
      [`POST /api/runs/${RUN}/steps/${STEP}/reject`]: { status: 200, body: { ...waiting, status: "REJECTED" } },
    });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const onDecided = vi.fn();
    render(
      <ApprovalBox runId={RUN} step={waiting} rejectLoops onDecided={onDecided} onStale={vi.fn()}>
        <p>설계: 덧셈</p>
      </ApprovalBox>,
      { wrapper },
    );
    expect(screen.getByText("설계: 덧셈")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "반려" }));
    expect(confirm.mock.calls[0][0]).toContain("앞 단계부터 다시");
    await waitFor(() => expect(onDecided).toHaveBeenCalled());
    expect(calls[0].url).toBe(`/api/runs/${RUN}/steps/${STEP}/reject`);
  });
});
