// 흐름 편집에서 스킬 추가(스킬 노드 칸): 공식 저장소 한 번에 등록 → 찾기 → 설치하면 이은 단계로 설치하고 그 칸에 고른다.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { filterSourceSkills, OFFICIAL_SKILLS_REPO } from "@/components/SkillAddDialog";
import { SingleSkillField } from "@/components/SkillPicker";
import type { SkillPreview } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";
import { BUILTIN, makeSkill } from "@/test/fixtures";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

afterEach(cleanup);

const SHA = "e".repeat(40);
const SOURCE = {
  id: "src1",
  repo: OFFICIAL_SKILLS_REPO,
  name: "anthropic-agent-skills",
  kind: "marketplace",
  pluginCount: 2,
  skillCount: 3,
  fetchedAt: null,
  fetchedCommit: SHA,
  url: "https://github.com/anthropics/skills",
  createdAt: null,
};
const MARKET_SKILLS = [
  { plugin: "document-skills", name: "pdf", repo: OFFICIAL_SKILLS_REPO, path: "skills/pdf/SKILL.md", commitSha: SHA, installedSkillId: null },
  { plugin: "document-skills", name: "xlsx", repo: OFFICIAL_SKILLS_REPO, path: "skills/xlsx/SKILL.md", commitSha: SHA, installedSkillId: null },
  { plugin: "example-skills", name: "skill-creator", repo: OFFICIAL_SKILLS_REPO, path: "skills/skill-creator/SKILL.md", commitSha: SHA, installedSkillId: null },
];
const PREVIEW: SkillPreview = {
  repo: OFFICIAL_SKILLS_REPO,
  path: "skills/skill-creator/SKILL.md",
  commitSha: SHA,
  contentHash: "f".repeat(64),
  name: "skill-creator",
  description: "스킬 만들기",
  license: null,
  stars: null,
  url: "https://github.com/anthropics/skills/tree/main/skills/skill-creator",
  files: [{ path: "SKILL.md", size: 20, content: "# skill-creator" }],
  skipped: [],
  totalSize: 20,
  existingSkillId: null,
};

describe("마켓플레이스 스킬 찾기", () => {
  it("이름·플러그인 이름에 낱말이 모두 들어 있는 것만(대소문자 무시)", () => {
    expect(filterSourceSkills(MARKET_SKILLS, "").length).toBe(3);
    expect(filterSourceSkills(MARKET_SKILLS, "PDF").map((s) => s.name)).toEqual(["pdf"]);
    expect(filterSourceSkills(MARKET_SKILLS, "document").map((s) => s.name)).toEqual(["pdf", "xlsx"]);
    expect(filterSourceSkills(MARKET_SKILLS, "document x").map((s) => s.name)).toEqual(["xlsx"]);
    expect(filterSourceSkills(MARKET_SKILLS, "없음")).toEqual([]);
  });
});

describe("스킬 노드 칸의 스킬 추가", () => {
  it("내 스킬이 없으면 안내와 스킬 화면 링크(/design/skills/)", async () => {
    const { wrapper } = fakeApi({ "GET /api/skills": { skills: [BUILTIN] } });
    render(<SingleSkillField title="스킬" value={[]} onChange={() => {}} idPrefix="p" stages={["implement"]} />, { wrapper });
    const link = await screen.findByRole("link", { name: "스킬" });
    expect(link.getAttribute("href")).toBe("/design/skills/");
    expect(screen.getByText(/공식 스킬 저장소/)).toBeTruthy();
  });

  it("공식 저장소를 단추로 등록해 열고, 찾아서 설치하면 이은 단계로 설치하고 그 칸에 고른다", async () => {
    const installed = makeSkill({ name: "skill-creator", sourceKind: "MARKETPLACE", stages: ["implement", "review"] });
    let skills = [BUILTIN];
    const onChange = vi.fn();
    const { wrapper, calls } = fakeApi({
      "GET /api/skills": () => ({ skills }),
      "GET /api/skill-sources": { sources: [] },
      "POST /api/skill-sources": () => ({ status: 201, body: SOURCE }),
      "GET /api/skill-sources/src1/skills": {
        source: SOURCE,
        plugins: [
          { name: "document-skills", description: "", supported: true, reason: null, repo: OFFICIAL_SKILLS_REPO, commitSha: SHA, skillCount: 2 },
          { name: "example-skills", description: "", supported: true, reason: null, repo: OFFICIAL_SKILLS_REPO, commitSha: SHA, skillCount: 1 },
        ],
        skills: MARKET_SKILLS,
      },
      "GET /api/skills/github/preview": PREVIEW,
      "POST /api/skills/github/install": () => {
        skills = [BUILTIN, installed];
        return { status: 201, body: { skill: { ...installed, files: [] }, skipped: [], updated: false } };
      },
    });
    render(<SingleSkillField title="스킬" value={[]} onChange={onChange} idPrefix="p" stages={["implement", "review"]} />, { wrapper });
    fireEvent.click(await screen.findByTestId("p-add"));
    const dialog = await screen.findByRole("dialog");
    // 마켓플레이스 탭으로 열리고, 공식 저장소는 자동 등록이 아니라 단추로
    const official = await within(dialog).findByTestId("official-source");
    expect(official.textContent).toContain(OFFICIAL_SKILLS_REPO);
    fireEvent.click(within(official).getByRole("button", { name: "등록하고 열기" }));
    expect(calls.find((c) => c.method === "POST" && c.url === "/api/skill-sources")?.body).toEqual({ repo: OFFICIAL_SKILLS_REPO });

    const search = await within(dialog).findByTestId("source-skill-search");
    fireEvent.change(search, { target: { value: "creator" } });
    const rows = within(dialog).getAllByRole("listitem").filter((li) => li.hasAttribute("data-market-skill"));
    expect(rows.map((li) => li.getAttribute("data-market-skill"))).toEqual(["skill-creator"]);
    fireEvent.click(within(rows[0]).getByRole("button", { name: "미리 보기" }));
    await within(dialog).findByTestId("skill-preview");
    fireEvent.click(within(dialog).getByRole("button", { name: "설치" }));

    await waitFor(() => expect(onChange).toHaveBeenCalledWith([installed.id]));
    expect(calls.find((c) => c.url === "/api/skills/github/install")?.body).toMatchObject({
      repo: OFFICIAL_SKILLS_REPO,
      path: "skills/skill-creator/SKILL.md",
      stages: ["implement", "review"],
      sourceId: "src1",
      plugin: "example-skills",
    });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("공식 저장소를 이미 등록했으면 단추를 보이지 않는다", async () => {
    const { wrapper } = fakeApi({ "GET /api/skill-sources": { sources: [{ ...SOURCE, repo: "Anthropics/Skills" }] }, "GET /api/skills": { skills: [] } });
    render(<SingleSkillField title="스킬" value={[]} onChange={() => {}} idPrefix="p" stages={[]} />, { wrapper });
    fireEvent.click(await screen.findByTestId("p-add"));
    await screen.findByRole("button", { name: "열기" });
    expect(screen.queryByTestId("official-source")).toBeNull();
  });
});
