import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SkillAddDialog } from "@/components/SkillAddDialog";
import type { SaveResult, SkillPreview } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";
import { makeSkill } from "@/test/fixtures";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

afterEach(cleanup);

const SHA = "c".repeat(40);
const HASH = "d".repeat(64);

function saved(name: string): SaveResult {
  return { skill: { ...makeSkill({ name }), files: [] }, skipped: [], updated: false };
}

const PREVIEW: SkillPreview = {
  repo: "octo/skills",
  path: "skills/api-check/SKILL.md",
  commitSha: SHA,
  contentHash: HASH,
  name: "API 점검",
  description: "API 설계 점검표",
  license: null,
  stars: 42,
  url: "https://github.com/octo/skills/tree/x/skills/api-check",
  files: [{ path: "SKILL.md", size: 40, content: "---\nname: API 점검\n---\n<script>alert(1)</script>\n# 규칙" }],
  skipped: [{ path: "run.sh", reason: "NOT_MARKDOWN" }],
  totalSize: 40,
  existingSkillId: null,
};

describe("SkillAddDialog", () => {
  it("탭 4개를 오가며 패널을 바꾼다", async () => {
    const { wrapper } = fakeApi({
      "GET /api/skills/local": { available: true, skills: [] },
      "GET /api/skill-sources": { sources: [] },
    });
    render(<SkillAddDialog onClose={() => {}} onSaved={() => {}} />, { wrapper });
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["파일 올리기", "내 Claude 스킬", "GitHub 검색", "마켓플레이스"]);
    expect(screen.getByTestId("upload-tab")).toBeTruthy();
    fireEvent.click(tabs[1]);
    expect(await screen.findByText("스킬이 없습니다.")).toBeTruthy();
    fireEvent.click(tabs[3]);
    expect(await screen.findByTestId("marketplace-empty")).toBeTruthy();
    expect(tabs[3].getAttribute("aria-selected")).toBe("true");
    fireEvent.click(tabs[2]);
    expect(screen.getByTestId("github-tab")).toBeTruthy();
  });

  it("파일 올리기: .md만 글로 읽어 보내고 나머지는 받지 않음으로", async () => {
    const { wrapper, calls } = fakeApi({ "POST /api/skills/upload": { status: 201, body: saved("팀 규칙") } });
    const onSaved = vi.fn();
    render(<SkillAddDialog onClose={() => {}} onSaved={onSaved} />, { wrapper });
    const files = [
      new File(["# 팀 규칙"], "SKILL.md", { type: "text/markdown" }),
      new File(["참고"], "guide.md", { type: "text/markdown" }),
      new File(["echo"], "run.sh"),
    ];
    fireEvent.change(screen.getByTestId("upload-files"), { target: { files } });
    expect(screen.getByTestId("skipped").textContent).toContain("run.sh");
    fireEvent.click(screen.getByRole("button", { name: "올리기" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({
      files: [
        { path: "SKILL.md", content: "# 팀 규칙" },
        { path: "guide.md", content: "참고" },
      ],
      stages: ["design"],
    });
    expect(onSaved.mock.calls[0][0].skipped).toEqual([{ path: "run.sh", reason: "NOT_MARKDOWN" }]);
  });

  it("GitHub: 검색 → 미리 보기(글로만) → 미리 본 SHA·해시로 설치", async () => {
    const { wrapper, calls } = fakeApi({
      "GET /api/skills/github/search": {
        items: [
          {
            repo: "octo/skills",
            path: "skills/api-check/SKILL.md",
            name: "api-check",
            url: "https://github.com/octo/skills",
            stars: 42,
            license: null,
            pushedAt: null,
            description: "레포 설명",
            installedSkillId: null,
          },
        ],
        page: 1,
        totalCount: 1,
        hasMore: false,
      },
      "GET /api/skills/github/preview": PREVIEW,
      "POST /api/skills/github/install": { status: 201, body: saved("API 점검") },
    });
    const onSaved = vi.fn();
    render(<SkillAddDialog onClose={() => {}} onSaved={onSaved} initialTab="github" />, { wrapper });
    fireEvent.change(screen.getByLabelText("검색어"), { target: { value: "api review" } });
    fireEvent.click(screen.getByRole("button", { name: "검색" }));
    const results = await screen.findByTestId("github-results");
    expect(calls[0].url).toBe("/api/skills/github/search?q=api+review&page=1");
    fireEvent.click(within(results).getByRole("button", { name: "미리 보기" }));
    const preview = await screen.findByTestId("skill-preview");
    expect(document.querySelector("script")).toBeNull();
    expect(within(preview).getByText(/<script>alert\(1\)<\/script>/)).toBeTruthy();
    expect(within(preview).getByText("없음 ⚠")).toBeTruthy();
    expect(within(preview).getByTestId("skipped").textContent).toContain("run.sh");
    fireEvent.click(screen.getByRole("button", { name: "설치" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    const install = calls.find((c) => c.method === "POST")!;
    expect(install.body).toEqual({
      repo: "octo/skills",
      path: "skills/api-check/SKILL.md",
      commitSha: SHA,
      contentHash: HASH,
      stages: ["design"],
      sourceId: null,
      plugin: null,
    });
  });

  it("설치 때 내용이 바뀌었으면 다시 미리 보기를 권한다", async () => {
    const { wrapper } = fakeApi({
      "GET /api/skill-sources": { sources: [{ id: "s1", repo: "octo/market", name: "team-market", kind: "marketplace", pluginCount: 2, skillCount: 1, fetchedAt: null, fetchedCommit: SHA, url: "https://github.com/octo/market", createdAt: null }] },
      "GET /api/skill-sources/s1/skills": {
        source: { id: "s1", repo: "octo/market", name: "team-market", kind: "marketplace", pluginCount: 2, skillCount: 1, fetchedAt: null, fetchedCommit: SHA, url: "https://github.com/octo/market", createdAt: null },
        plugins: [
          { name: "design-kit", description: "", supported: true, reason: null, repo: "octo/market", commitSha: SHA, skillCount: 1 },
          { name: "danger", description: "", supported: false, reason: "COMMAND", repo: null, commitSha: null, skillCount: 0 },
        ],
        skills: [{ plugin: "design-kit", name: "review", repo: "octo/market", path: "plugins/design-kit/skills/review/SKILL.md", commitSha: SHA, installedSkillId: null }],
      },
      "GET /api/skills/github/preview": PREVIEW,
      "POST /api/skills/github/install": { status: 409, body: { error: { code: "SKILL_CONTENT_CHANGED", message: "내용이 바뀌었습니다" } } },
    });
    render(<SkillAddDialog onClose={() => {}} onSaved={() => {}} initialTab="marketplace" />, { wrapper });
    fireEvent.click(await screen.findByRole("button", { name: "열기" }));
    expect(await screen.findByText(/명령 실행/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "미리 보기" }));
    await screen.findByTestId("skill-preview");
    fireEvent.click(screen.getByRole("button", { name: "설치" }));
    expect(await screen.findByRole("button", { name: "다시 미리 보기" })).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain("다시 미리 보고");
  });
});
