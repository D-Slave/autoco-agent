// 레포별 이슈 보드: 이슈마다 진행 상태, 상태로 거르기, 기록 펼치기, 이슈에서 흐름을 골라 이슈 화면의 캔버스로 열기.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { phaseOf, RepoIssuesView } from "@/components/RepoIssuesView";
import { RunStartDialog } from "@/components/RunStartDialog";
import { indexNodeTypes } from "@/lib/graph";
import type { BoardIssue, IssueBoard, IssueRun, NodeTypesResponse } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";
import nodeTypes from "@/test/nodeTypes.json";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/repos/detail/" }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

afterEach(() => {
  cleanup();
  push.mockReset();
});

const REPO_ID = "r".repeat(32);
const REPO = {
  id: REPO_ID,
  repo: "D-Slave/dasibom",
  title: "D-Slave/dasibom",
  localPath: null,
  createdAt: "2026-12-13T00:00:00Z",
  lastCheckedAt: null,
  lastPassed: null,
  lastCheck: null,
};

function run(status: IssueRun["status"], over: Partial<IssueRun> = {}): IssueRun {
  return { id: `run-${status}`, flowId: "flow-1", flowName: "설계 흐름", status, createdAt: "2026-12-13T10:00:00Z", finishedAt: null, pr: null, ...over };
}

function issue(number: number, title: string, runs: IssueRun[]): BoardIssue {
  return {
    number,
    title,
    state: "open",
    url: `https://github.com/D-Slave/dasibom/issues/${number}`,
    labels: ["feat"],
    author: "octo",
    comments: 0,
    updatedAt: "2026-12-13T09:00:00Z",
    runs,
  };
}

const BOARD: IssueBoard = {
  repo: REPO,
  state: "open",
  truncated: false,
  issues: [
    issue(5, "목격 위치 공유", []),
    issue(4, "반경 검색", [run("RUNNING")]),
    issue(2, "SNS 공유 카드", [run("WAITING_HUMAN"), run("FAILED", { id: "run-old" })]),
    issue(1, "즐겨찾기 알림", [run("SUCCEEDED", { pr: { url: "https://github.com/D-Slave/dasibom/pull/9", number: 9 } })]),
  ],
};

const FLOW = {
  id: "flow-1",
  name: "설계 흐름",
  version: 1,
  graph: { nodes: [{ id: "trigger", type: "trigger.manual", typeVersion: 1, params: {}, position: { x: 0, y: 0 } }], edges: [] },
  validation: { valid: true, issues: [] },
  createdAt: null,
  updatedAt: null,
};

describe("이슈 진행 상태", () => {
  it("가장 최근 실행으로 정한다", () => {
    expect(BOARD.issues.map(phaseOf)).toEqual(["none", "active", "waiting", "done"]);
    expect(phaseOf(issue(9, "x", [run("REJECTED")]))).toBe("stopped");
  });
});

describe("이슈 보드", () => {
  it("이슈마다 상태·PR·다음 할 일을 보이고 상태로 거른다", async () => {
    const { wrapper } = fakeApi({ [`GET /api/repos/${REPO_ID}/issues`]: BOARD });
    render(<RepoIssuesView repoId={REPO_ID} />, { wrapper });
    const table = await screen.findByTestId("issue-table");
    expect(screen.getByTestId("board-repo").textContent).toBe("D-Slave/dasibom");
    const row = (n: number) => table.querySelector(`tr[data-issue="${n}"]`) as HTMLElement;
    expect(row(5).dataset.phase).toBe("none");
    expect(within(row(2)).getByTestId("issue-approve").getAttribute("href")).toBe(`/repos/issue/?id=${REPO_ID}&n=2&run=run-WAITING_HUMAN`);
    expect(within(row(5)).getByTestId("issue-open").getAttribute("href")).toBe(`/repos/issue/?id=${REPO_ID}&n=5`);
    expect(within(row(1)).getByText("PR #9").getAttribute("href")).toBe("https://github.com/D-Slave/dasibom/pull/9");
    expect(within(row(4)).getByText("보기")).toBeTruthy();

    // 기록 펼치기
    fireEvent.click(within(row(2)).getByText("기록 2개"));
    expect(table.querySelector('tr[data-history="2"]')?.textContent).toContain("실패");

    // 승인 대기만
    fireEvent.click(screen.getByText("승인 대기 1"));
    expect([...table.querySelectorAll("tr[data-issue]")].map((tr) => tr.getAttribute("data-issue"))).toEqual(["2"]);
    fireEvent.click(screen.getByText("끝남 1"));
    expect([...table.querySelectorAll("tr[data-issue]")].map((tr) => tr.getAttribute("data-issue"))).toEqual(["1"]);
  });

  it("닫힌 이슈를 고르면 state를 바꿔 다시 읽는다", async () => {
    const { wrapper, calls } = fakeApi({ [`GET /api/repos/${REPO_ID}/issues`]: (_b: unknown, url: string) => ({ ...BOARD, issues: url.includes("closed") ? [] : BOARD.issues }) });
    render(<RepoIssuesView repoId={REPO_ID} />, { wrapper });
    await screen.findByTestId("issue-table");
    fireEvent.change(screen.getByTestId("board-state"), { target: { value: "closed" } });
    expect((await screen.findByTestId("board-empty")).textContent).toBe("이슈가 없습니다.");
    expect(calls.map((c) => c.url)).toContain(`/api/repos/${REPO_ID}/issues?state=closed`);
  });

  it("이슈에서 흐름을 누르면 레포·이슈 번호를 채워 바로 실행하고 이슈 화면으로 간다", async () => {
    const { wrapper, calls } = fakeApi({
      [`GET /api/repos/${REPO_ID}/issues`]: BOARD,
      "GET /api/node-types": nodeTypes,
      "GET /api/flows": {
        flows: [
          { id: "flow-label", name: "라벨 흐름", version: 1, nodeCount: 1, valid: true, createdAt: null, updatedAt: null, trigger: "trigger.issue_label" },
          { id: "flow-bad", name: "고칠 흐름", version: 1, nodeCount: 1, valid: false, createdAt: null, updatedAt: null, trigger: "trigger.manual" },
          { id: "flow-1", name: "설계 흐름", version: 1, nodeCount: 1, valid: true, createdAt: null, updatedAt: null, trigger: "trigger.manual" },
        ],
      },
      "GET /api/flows/flow-1": FLOW,
      "POST /api/flows/flow-1/runs": { status: 201, body: { id: "new-run" } },
    });
    render(<RepoIssuesView repoId={REPO_ID} />, { wrapper });
    const table = await screen.findByTestId("issue-table");
    fireEvent.click(within(table.querySelector('tr[data-issue="5"]') as HTMLElement).getByTestId("issue-run"));
    const pick = await screen.findByTestId("flow-pick");
    await waitFor(() => expect(pick.textContent).toContain("설계 흐름"));
    expect(pick.textContent).not.toContain("라벨 흐름");
    expect(pick.textContent).not.toContain("고칠 흐름");
    // 고쳐서 실행: 이슈 화면에 그 흐름의 캔버스를 연다
    expect(within(pick).getByTestId("flow-pick-edit").getAttribute("href")).toBe(`/repos/issue/?id=${REPO_ID}&n=5&edit=flow-1`);
    await waitFor(() => expect((within(pick).getByText("설계 흐름").closest("button") as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(pick).getByText("설계 흐름"));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/repos/issue/?id=${REPO_ID}&n=5&run=new-run`));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ inputs: { repo: "D-Slave/dasibom", issue: 5 } });
  });

  it("실행 창은 이번 실행용으로 고친 그래프를 함께 보낸다(sendGraph)", async () => {
    const { wrapper, calls } = fakeApi({
      "GET /api/node-types": nodeTypes,
      "POST /api/flows/flow-1/runs": { status: 201, body: { id: "new-run" } },
    });
    const onStarted = vi.fn();
    const index = indexNodeTypes((nodeTypes as NodeTypesResponse).nodeTypes);
    render(
      <RunStartDialog
        flowId="flow-1"
        flowName="설계 흐름"
        graph={FLOW.graph}
        index={index}
        initialValues={{ repo: "D-Slave/dasibom", issue: 5 }}
        sendGraph
        onClose={() => undefined}
        onStarted={onStarted}
      />,
      { wrapper },
    );
    const dialog = screen.getByRole("dialog", { name: "실행 시작" });
    expect((dialog.querySelector("#run-input-repo") as HTMLInputElement).value).toBe("D-Slave/dasibom");
    expect((dialog.querySelector("#run-input-issue") as HTMLInputElement).value).toBe("5");
    fireEvent.click(within(dialog).getByRole("button", { name: "실행" }));
    await waitFor(() => expect(onStarted).toHaveBeenCalled());
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ inputs: { repo: "D-Slave/dasibom", issue: 5 }, graph: FLOW.graph });
  });
});
