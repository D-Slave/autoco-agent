// 레포 작업 공간: 왼쪽 레포 목록(승인 대기·진행 중 수), 첫 화면이 마지막 레포로 가기, 이슈 상세(본문·흐름 실행·진행 단계 줄).
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { IssueDetailView, stageLine } from "@/components/IssueDetailView";
import { RepoHome, RepoLayout } from "@/components/RepoLayout";
import { issuePageOf } from "@/components/RunDetailView";
import { indexNodeTypes } from "@/lib/graph";
import type { IssueRun, NodeTypesResponse, Repo } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";
import nodeTypes from "@/test/nodeTypes.json";

const replace = vi.fn();
let search = new URLSearchParams();
let pathname = "/repos/detail/";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
  usePathname: () => pathname,
  useSearchParams: () => search,
}));
vi.mock("next/link", () => ({
  default: ({ href, children, onClick, ...rest }: { href: string; children: React.ReactNode; onClick?: () => void }) => (
    <a href={href} onClick={onClick} {...rest}>
      {children}
    </a>
  ),
}));

// 편집 캔버스(React Flow)가 크기를 재는 데 쓴다: jsdom에는 없다
class NoResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoResizeObserver as unknown as typeof ResizeObserver;

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  cleanup();
  replace.mockReset();
});

function repo(id: string, name: string, runs = { waiting: 0, active: 0 }): Repo {
  return { id, repo: name, title: name, localPath: null, createdAt: "2026-12-13T00:00:00Z", lastCheckedAt: null, lastPassed: null, lastCheck: null, runs };
}

const A = repo("a".repeat(32), "D-Slave/dasibom", { waiting: 1, active: 2 });

const FLOW = {
  id: "flow-1",
  name: "설계 흐름",
  version: 1,
  graph: { nodes: [{ id: "trigger", type: "trigger.manual", typeVersion: 1, params: {}, position: { x: 0, y: 0 } }], edges: [] },
  validation: { valid: true, issues: [] },
  createdAt: null,
  updatedAt: null,
};
const B = repo("b".repeat(32), "octo/hello");

describe("왼쪽 레포 목록", () => {
  it("레포마다 승인 대기·진행 중 수를 보이고 지금 레포를 표시한다", async () => {
    search = new URLSearchParams({ id: A.id });
    pathname = "/repos/detail/";
    const { wrapper } = fakeApi({ "GET /api/repos": { repos: [A, B] } });
    render(<RepoLayout>본문</RepoLayout>, { wrapper });
    const side = await screen.findByTestId("repo-side");
    await waitFor(() => expect(within(side).getAllByTestId("repo-side-link")).toHaveLength(2));
    const [first, second] = within(side).getAllByTestId("repo-side-link");
    expect(first.getAttribute("href")).toBe(`/repos/detail/?id=${A.id}`);
    expect(first.className).toContain("active");
    expect(first.querySelector(".tone-warn")?.textContent).toBe("1");
    expect(first.querySelector(".tone-info")?.textContent).toBe("2");
    expect(second.className).not.toContain("active");
    expect(second.querySelector(".badge")).toBeNull();
    expect(within(side).getByText("+ 레포 추가").getAttribute("href")).toBe("/repos/manage/?add=1");
  });
});

describe("첫 화면", () => {
  it("마지막에 본 레포(없으면 첫 레포)의 이슈 목록으로 간다", async () => {
    window.localStorage.setItem("autoco.lastRepo", B.id);
    const { wrapper } = fakeApi({ "GET /api/repos": { repos: [A, B] } });
    render(<RepoHome />, { wrapper });
    await waitFor(() => expect(replace).toHaveBeenCalledWith(`/repos/detail/?id=${B.id}`));
    cleanup();
    replace.mockReset();
    window.localStorage.setItem("autoco.lastRepo", "gone");
    render(<RepoHome />, { wrapper });
    await waitFor(() => expect(replace).toHaveBeenCalledWith(`/repos/detail/?id=${A.id}`));
  });

  it("레포가 없으면 등록 안내", async () => {
    const { wrapper } = fakeApi({ "GET /api/repos": { repos: [] } });
    render(<RepoHome />, { wrapper });
    expect((await screen.findByTestId("repo-home-empty")).textContent).toContain("레포를 등록하세요");
    expect(replace).not.toHaveBeenCalled();
  });
});

describe("이슈 상세", () => {
  const ISSUE = {
    number: 2,
    title: "SNS 공유 카드",
    state: "open" as const,
    url: "https://github.com/D-Slave/dasibom/issues/2",
    labels: ["feat"],
    author: "octo",
    comments: 0,
    updatedAt: "2026-12-13T09:00:00Z",
    body: "## 원하는 것\n\n<script>x</script> 카드 공유",
    runs: [] as IssueRun[],
  };

  it("실행이 없으면 지난번 흐름(없으면 첫 흐름)을 편집 캔버스로 열고, 본문은 접어 둔다", async () => {
    const { wrapper } = fakeApi({
      [`GET /api/repos/${A.id}/issues/2`]: { repo: A, issue: ISSUE },
      "GET /api/node-types": nodeTypes,
      "GET /api/flows": {
        flows: [
          { id: "flow-label", name: "라벨 흐름", version: 1, nodeCount: 1, valid: true, createdAt: null, updatedAt: null, trigger: "trigger.issue_label" },
          { id: "flow-1", name: "설계 흐름", version: 1, nodeCount: 1, valid: true, createdAt: null, updatedAt: null, trigger: "trigger.manual" },
        ],
      },
      "GET /api/flows/flow-1": FLOW,
    });
    render(<IssueDetailView repoId={A.id} number={2} runId={null} />, { wrapper });
    const detail = await screen.findByTestId("issue-detail");
    expect(detail.textContent).toContain("SNS 공유 카드");
    expect(screen.getByTestId("issue-body").hasAttribute("open")).toBe(false);
    expect(screen.getByTestId("issue-body").querySelector("script")).toBeNull();
    expect(screen.getByTestId("issue-body").textContent).toContain("<script>x</script> 카드 공유");
    expect(window.localStorage.getItem("autoco.lastRepo")).toBe(A.id);
    expect(await screen.findByTestId("issue-no-runs")).toBeTruthy();
    const picker = (await screen.findByTestId("issue-run-flow")) as HTMLSelectElement;
    expect(picker.value).toBe("flow-1");
    expect([...picker.options].map((o) => o.value)).toEqual(["flow-1"]);
    // 오른쪽 칸은 노드 추가 메뉴뿐, 실행 단추는 캔버스 아래 도구줄에
    const side = await screen.findByTestId("issue-side-panel");
    expect(within(side).getByTestId("palette").textContent).toContain("노드 추가");
    expect(within(side).queryByTestId("validation")).toBeNull();
    expect(screen.getByTestId("issue-run-start").textContent).toBe("▶ 이대로 실행");
    // 맨 위는 제목 한 줄, 설계 시작·본문은 아래 이슈 칸에
    expect(screen.getByTestId("issue-titlebar").textContent).toContain("SNS 공유 카드");
    expect(within(screen.getByTestId("issue-info")).getByTestId("issue-design")).toBeTruthy();
  });

  it("바로 실행할 흐름이 없으면 흐름 화면으로 안내한다", async () => {
    const { wrapper } = fakeApi({
      [`GET /api/repos/${A.id}/issues/2`]: { repo: A, issue: ISSUE },
      "GET /api/node-types": nodeTypes,
      "GET /api/flows": { flows: [] },
    });
    render(<IssueDetailView repoId={A.id} number={2} runId={null} />, { wrapper });
    expect((await screen.findByTestId("issue-no-flows")).textContent).toContain("흐름");
  });

  it("이슈 화면에서는 왼쪽 레포 목록을 숨긴다", () => {
    pathname = "/repos/issue/";
    const { wrapper } = fakeApi({ "GET /api/repos": { repos: [A] }, "GET /api/setup": { items: [], done: true } });
    render(<RepoLayout>본문</RepoLayout>, { wrapper });
    expect(screen.queryByTestId("repo-side")).toBeNull();
    expect(screen.getByText("본문")).toBeTruthy();
    pathname = "/repos/detail/";
  });

  it("진행 단계 줄은 시작·실행기·스킬 노드를 빼고 노드 이름으로", () => {
    const index = indexNodeTypes((nodeTypes as unknown as NodeTypesResponse).nodeTypes);
    const run: IssueRun = {
      id: "r1",
      flowId: "f",
      flowName: "설계 흐름",
      status: "WAITING_HUMAN",
      createdAt: null,
      finishedAt: null,
      pr: null,
      steps: [
        { nodeId: "trigger", nodeType: "trigger.manual", typeVersion: 1, status: "SUCCEEDED", iteration: 0 },
        { nodeId: "design", nodeType: "ai.design", typeVersion: 2, status: "WAITING_HUMAN", iteration: 0 },
        { nodeId: "x", nodeType: "unknown.node", typeVersion: 1, status: "PENDING", iteration: 0 },
      ],
    };
    const line = stageLine(run, index);
    expect(line.map((s) => s.nodeId)).toEqual(["design", "x"]);
    expect(line[0].title).toBe("AI 설계");
    expect(line[1].title).toBe("x");
  });
});

describe("실행 화면에서 이슈 화면으로", () => {
  it("등록한 레포의 이슈면 이슈 화면 주소(대소문자 무시)", () => {
    expect(issuePageOf({ repo: "d-slave/DASIBOM", issue: 2 }, [A, B])).toEqual({ href: `/repos/issue/?id=${A.id}&n=2`, label: "D-Slave/dasibom #2" });
    expect(issuePageOf({ repo: "other/x", issue: 2 }, [A])).toBeNull();
    expect(issuePageOf({ repo: "D-Slave/dasibom" }, [A])).toBeNull();
  });
});
