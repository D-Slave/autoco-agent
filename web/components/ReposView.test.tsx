// 레포 화면·레포 고르는 칸(설계 P4 4.4).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RepoInput } from "@/components/RepoInput";
import { ReposView } from "@/components/ReposView";
import { SchemaForm } from "@/components/SchemaForm";
import { RepoCheckList } from "@/components/SetupView";
import { checkMark, findRepo, shortPath, shouldOfferRegister, validRepo } from "@/lib/repos";
import { parseFormSchema, widgetOf } from "@/lib/schema";
import type { FieldSchema, FolderListing, FormValues, Repo, RepoCheckResult } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";
import nodeTypes from "@/test/nodeTypesP4.json";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/repos/" }));

afterEach(cleanup);

const HOME = "/Users/me";

function repo(name: string, extra: Partial<Repo> = {}): Repo {
  return {
    id: name.replace("/", "-").padEnd(32, "0").slice(0, 32),
    repo: name,
    title: name,
    localPath: null,
    createdAt: "2026-12-12T00:00:00Z",
    lastCheckedAt: null,
    lastPassed: null,
    lastCheck: null,
    ...extra,
  };
}

describe("레포 도우미", () => {
  it("owner/name 모양·목록 찾기·등록 권하기", () => {
    expect(validRepo("octo/hello")).toBe(true);
    expect(validRepo("octo/hello.git")).toBe(false);
    expect(validRepo("octo/..")).toBe(false);
    expect(validRepo("octo")).toBe(false);
    const list = [repo("Octo/Hello")];
    expect(findRepo(list, " octo/hello ")?.repo).toBe("Octo/Hello");
    expect(shouldOfferRegister(list, "octo/hello")).toBe(false);
    expect(shouldOfferRegister(list, "octo/other")).toBe(true);
    expect(shouldOfferRegister(list, "octo/")).toBe(false);
    expect(shouldOfferRegister(undefined, "octo/other")).toBe(false); // 목록을 모르면 묻지 않는다
  });

  it("로컬 검사 설정 줄: 다름·로컬만은 확인, 없음은 흐리게", () => {
    expect(checkMark({ passed: true })).toEqual({ text: "통과", tone: "tone-ok" });
    expect(checkMark({ passed: false, state: "invalid" }).tone).toBe("tone-bad");
    expect(checkMark({ passed: null, state: "differs" })).toEqual({ text: "확인", tone: "tone-warn" });
    expect(checkMark({ passed: null, state: "localOnly" }).tone).toBe("tone-warn");
    expect(checkMark({ passed: null, state: "missing" }).text).toBe("없음");
    expect(checkMark({ passed: null }).text).toBe("보지 않음");
  });

  it("경로를 홈 기준으로 짧게", () => {
    expect(shortPath(`${HOME}/code/a`, HOME)).toBe("~/code/a");
    expect(shortPath(HOME, HOME)).toBe("~");
    expect(shortPath(`${HOME}x/a`, HOME)).toBe(`${HOME}x/a`);
  });

  it("트리거의 레포 칸은 레포 고르는 칸으로 그린다(수동 시작 기본 레포·실행 입력·라벨 트리거)", () => {
    const types = nodeTypes.nodeTypes as unknown as { type: string; paramsSchema: unknown; runInputsSchema: unknown }[];
    const manual = types.find((t) => t.type === "trigger.manual")!;
    const label = types.find((t) => t.type === "trigger.issue_label")!;
    const widget = (schema: unknown, name: string) => widgetOf(parseFormSchema(schema)!.schema.properties[name] as FieldSchema);
    expect(widget(manual.paramsSchema, "defaultRepo")).toBe("repo");
    expect(widget(manual.runInputsSchema, "repo")).toBe("repo");
    expect(widget(label.paramsSchema, "repo")).toBe("repo");
  });
});

describe("레포 고르는 칸", () => {
  function Form({ initial = {} }: { initial?: FormValues }) {
    const manual = (nodeTypes.nodeTypes as unknown as { type: string; runInputsSchema: unknown }[]).find((t) => t.type === "trigger.manual")!;
    const parsed = parseFormSchema(manual.runInputsSchema)!;
    const [values, setValues] = useState<FormValues>(initial);
    return (
      <>
        <SchemaForm parsed={parsed} values={values} errors={{}} onChange={setValues} idPrefix="run-input" />
        <output data-testid="values">{JSON.stringify(values)}</output>
      </>
    );
  }

  it("등록한 레포를 목록으로 보이고, 직접 입력한 레포는 한 줄로 등록을 권한다", async () => {
    const list = [repo("octo/hello", { title: "헬로", localPath: `${HOME}/code/hello` })];
    const { wrapper, calls } = fakeApi({
      "GET /api/repos": () => ({ repos: list }),
      "POST /api/repos": (body: unknown) => {
        const saved = repo((body as { repo: string }).repo);
        list.push(saved);
        return { status: 201, body: { ...saved, created: true } };
      },
    });
    render(<Form />, { wrapper });
    const input = screen.getByLabelText("레포") as HTMLInputElement;
    const options = await waitFor(() => {
      const found = [...document.querySelectorAll("#run-input-repo-repos option")] as HTMLOptionElement[];
      expect(found).toHaveLength(1);
      return found;
    });
    expect(options[0].value).toBe("octo/hello");
    expect(options[0].textContent).toBe("헬로 · 로컬 폴더 있음");
    expect(input.getAttribute("list")).toBe("run-input-repo-repos");

    fireEvent.change(input, { target: { value: "octo/hello" } });
    expect(screen.getByText("헬로")).toBeTruthy();
    expect(screen.queryByTestId("run-input-repo-register")).toBeNull();

    fireEvent.change(input, { target: { value: "octo/new" } });
    expect(screen.getByTestId("values").textContent).toBe('{"repo":"octo/new"}');
    const line = screen.getByTestId("run-input-repo-register");
    fireEvent.click(within(line).getByRole("button", { name: "레포 목록에 등록" }));
    await screen.findByText(/octo\/new를 등록했습니다/);
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ repo: "octo/new" });
    expect(screen.queryByTestId("run-input-repo-register")).toBeNull();
  });

  it("시작하기 칸은 등록을 권하지 않는다(점검이 통과하면 스스로 등록)", async () => {
    const { wrapper } = fakeApi({ "GET /api/repos": { repos: [] } });
    function Setup() {
      const [value, setValue] = useState("octo/new");
      return <RepoInput id="setup-repo" value={value} onChange={setValue} offerRegister={false} />;
    }
    render(<Setup />, { wrapper });
    await waitFor(() => expect(document.querySelector("#setup-repo-repos")).toBeTruthy());
    expect(screen.queryByTestId("setup-repo-register")).toBeNull();
  });
});

describe("레포 화면", () => {
  const listing = (path: string, folders: FolderListing["folders"], extra: Partial<FolderListing> = {}): FolderListing => ({
    path,
    home: HOME,
    parent: path === HOME ? null : HOME,
    isRepo: false,
    folders,
    truncated: false,
    ...extra,
  });

  it("폴더를 한 단계씩 열어 git 폴더를 고르면 origin의 레포로 등록한다", async () => {
    const saved: Repo[] = [];
    const { wrapper, calls } = fakeApi({
      "GET /api/repos": () => ({ repos: saved }),
      [`GET /api/fs/folders`]: (_body: unknown, url: string) => {
        const path = new URL(url, "http://x").searchParams.get("path");
        if (path === `${HOME}/code`) return listing(`${HOME}/code`, [{ name: "hello", path: `${HOME}/code/hello`, isRepo: true }]);
        return listing(HOME, [
          { name: "code", path: `${HOME}/code`, isRepo: false },
          { name: "Documents", path: `${HOME}/Documents`, isRepo: false },
        ]);
      },
      "POST /api/repos/inspect": { path: `${HOME}/code/hello`, repo: "octo/hello", branch: "dev" },
      "POST /api/repos": () => {
        const row = repo("octo/hello", { localPath: `${HOME}/code/hello` });
        saved.push(row);
        return { status: 201, body: { ...row, created: true } };
      },
    });
    render(<ReposView />, { wrapper });
    await screen.findByText(/등록한 레포가 없습니다/);
    fireEvent.click(screen.getByRole("button", { name: "+ 레포 추가" }));
    const dialog = screen.getByRole("dialog", { name: "레포 추가" });
    const picker = await within(dialog).findByTestId("folder-picker");
    expect(within(picker).getByTestId("folder-current").textContent).toBe("~");
    fireEvent.click(within(picker).getByRole("button", { name: "📁 code" }));
    await waitFor(() => expect(within(picker).getByTestId("folder-current").textContent).toBe("~/code"));
    const row = picker.querySelector('[data-folder="hello"]') as HTMLElement;
    expect(within(row).getByText("git")).toBeTruthy();
    fireEvent.click(within(row).getByRole("button", { name: "고르기" }));
    const found = await within(dialog).findByTestId("repo-inspect");
    expect(found.textContent).toContain("octo/hello");
    expect(found.textContent).toContain("지금 브랜치 dev");
    expect(found.textContent).toContain("~/code/hello");
    fireEvent.click(within(found).getByRole("button", { name: "이 레포 등록" }));
    await screen.findByText("octo/hello를 등록했습니다.");
    expect(calls.find((c) => c.method === "POST" && c.url === "/api/repos")?.body).toEqual({ path: `${HOME}/code/hello` });
    const table = await screen.findByTestId("repo-table");
    expect(within(table).getByText(`${HOME}/code/hello`)).toBeTruthy();
  });

  it("경로를 직접 넣을 수 있고, 서버 오류 글을 보인다", async () => {
    const { wrapper } = fakeApi({
      "GET /api/repos": { repos: [] },
      "GET /api/fs/folders": listing(HOME, []),
      "POST /api/repos/inspect": { status: 422, body: { error: { code: "NOT_GITHUB_REPO", message: "GitHub 레포가 아닙니다" } } },
    });
    render(<ReposView />, { wrapper });
    fireEvent.click(await screen.findByRole("button", { name: "+ 레포 추가" }));
    const dialog = screen.getByRole("dialog", { name: "레포 추가" });
    fireEvent.change(within(dialog).getByLabelText("폴더 경로"), { target: { value: "~/code/gitlab" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "확인" }));
    expect(await within(dialog).findByText(/GitHub 레포가 아닙니다/)).toBeTruthy();
  });

  it("점검하면 결과(로컬 검사 설정 줄 포함)를 보이고 표의 마지막 점검을 바꾼다", async () => {
    const row = repo("octo/hello", { localPath: `${HOME}/code/hello` });
    const result: RepoCheckResult = {
      repo: "octo/hello",
      passed: true,
      setupHosts: [],
      checks: [
        { key: "exists", passed: true, detail: null },
        { key: "localChecksConfig", passed: null, detail: "로컬 파일이 기본 브랜치와 다릅니다", state: "differs" },
      ],
    };
    const { wrapper } = fakeApi({
      "GET /api/repos": { repos: [row] },
      [`POST /api/repos/${row.id}/check`]: { result, repo: { ...row, lastCheckedAt: "2026-12-12T01:00:00Z", lastPassed: true, lastCheck: result } },
    });
    render(<ReposView />, { wrapper });
    const table = await screen.findByTestId("repo-table");
    expect(within(table).getByText("점검 안 함")).toBeTruthy();
    fireEvent.click(within(table).getByRole("button", { name: "점검" }));
    const local = await waitFor(() => {
      const found = document.querySelector('[data-check="localChecksConfig"]');
      expect(found).toBeTruthy();
      return found as HTMLElement;
    });
    expect(local.dataset.state).toBe("differs");
    expect(local.textContent).toContain("확인");
    expect(local.textContent).toContain("로컬 .autoco-agent.yml");
    expect(within(table).getByText("쓸 수 있음")).toBeTruthy();
  });

  it("시작하기의 점검 결과도 같은 목록으로 그린다", () => {
    render(
      <RepoCheckList
        result={{ repo: "octo/hello", passed: false, setupHosts: ["registry.npmjs.org"], checks: [{ key: "push", passed: false, detail: "read" }] }}
      />,
    );
    expect(screen.getByText("고칠 것이 있음")).toBeTruthy();
    expect(screen.getByText("registry.npmjs.org")).toBeTruthy();
  });
});
