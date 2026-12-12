import { describe, expect, it } from "vitest";
import { ApiError } from "@/lib/api";
import { parseFormSchema } from "@/lib/schema";
import {
  addSkill,
  describeSelection,
  designNodeOf,
  docPathProblem,
  MAX_SKILLS,
  moveSkill,
  planUpload,
  removeSkill,
  skillErrorText,
  skillIdsFrom,
  sourceText,
} from "@/lib/skills";
import { BUILTIN, makeSkill, skillId } from "@/test/fixtures";

describe("스킬 고르기 목록", () => {
  it("더하기는 중복·상한을 막고, 빼기·순서 바꾸기는 끝에서 멈춘다", () => {
    const ids = Array.from({ length: MAX_SKILLS }, (_, i) => skillId(i + 10));
    expect(addSkill(ids, skillId(99))).toBe(ids);
    expect(addSkill([skillId(10)], skillId(10))).toEqual([skillId(10)]);
    expect(removeSkill([skillId(10), skillId(11)], skillId(10))).toEqual([skillId(11)]);
    expect(moveSkill(["a", "b", "c"], 2, -1)).toEqual(["a", "c", "b"]);
    expect(moveSkill(["a", "b"], 0, -1)).toEqual(["a", "b"]);
    expect(moveSkill(["a", "b"], 1, 1)).toEqual(["a", "b"]);
  });

  it("저장된 값에서 모양이 틀린 id·중복·내장을 뺀다", () => {
    const value = [skillId(1), "nope", skillId(2), skillId(2), 7, skillId(3)];
    expect(skillIdsFrom(value, new Set([skillId(1)]))).toEqual([skillId(2), skillId(3)]);
    expect(skillIdsFrom("x")).toEqual([]);
  });

  it("고른 것 중 쓸 수 없는 것·라이선스 없음·외부 스킬을 가른다", () => {
    const a = makeSkill({ totalSize: 100 });
    const b = makeSkill({ sourceKind: "GITHUB", license: null, totalSize: 200, source: { repo: "o/r", commitSha: "abcdef1234567" } });
    const off = makeSkill({ enabled: false });
    const sel = describeSelection([b.id, off.id, a.id, skillId(999)], [BUILTIN, a, b, off], "design");
    expect(sel.chosen.map((s) => s.id)).toEqual([b.id, a.id]);
    expect(sel.missing).toEqual([off.id, skillId(999)]);
    expect(sel.totalSize).toBe(300);
    expect(sel.noLicense).toEqual([b]);
    expect(sel.external).toEqual([b]);
    expect(sourceText(b)).toBe("GitHub · o/r@abcdef1");
  });
});

describe("파일 올리기 계획", () => {
  it(".md만 올리고 나머지·숨김은 받지 않음으로", () => {
    const blob = new Blob(["x"]);
    const plan = planUpload([
      { path: "team/SKILL.md", file: blob },
      { path: "team/refs/a.md", file: blob },
      { path: "team/run.sh", file: blob },
      { path: "team/.git/HEAD.md", file: blob },
    ]);
    expect(plan.files.map((f) => f.path)).toEqual(["team/SKILL.md", "team/refs/a.md"]);
    expect(plan.skipped).toEqual([
      { path: "team/run.sh", reason: "NOT_MARKDOWN" },
      { path: "team/.git/HEAD.md", reason: "HIDDEN" },
    ]);
  });
});

describe("설계 문서 경로 틀(4장)", () => {
  it("맞는 틀", () => {
    expect(docPathProblem("docs/specs/{date}-issue-{number}.md")).toBeNull();
    expect(docPathProblem("docs/agent/issue-{number}.md")).toBeNull();
  });
  it("틀린 틀", () => {
    expect(docPathProblem("")).not.toBeNull();
    expect(docPathProblem("/abs.md")).not.toBeNull();
    expect(docPathProblem("docs/../x.md")).not.toBeNull();
    expect(docPathProblem("docs/.hidden/x.md")).not.toBeNull();
    expect(docPathProblem("docs/{title}.md")).not.toBeNull();
    expect(docPathProblem("docs/x.txt")).not.toBeNull();
    expect(docPathProblem("docs/한글.md")).not.toBeNull();
    expect(docPathProblem("docs//x.md")).not.toBeNull();
  });
});

describe("오류 문구", () => {
  it("규칙 이름·이유를 풀어 쓴다", () => {
    expect(skillErrorText(new ApiError(422, "SKILL_INVALID", "스킬 파일이 규칙에 맞지 않습니다", { rule: "SKILL_MD_MISSING" }))).toContain("SKILL.md");
    expect(skillErrorText(new ApiError(422, "SKILL_TOO_LARGE", "너무 큽니다", { rule: "RUN_SIZE" }))).toContain("256KB");
    expect(skillErrorText(new ApiError(422, "SKILL_UNAVAILABLE", "x", { nodeId: "design", index: 1, reason: "DISABLED" }))).toContain("2번째");
    expect(skillErrorText(new ApiError(503, "GITHUB_UNAVAILABLE", "x"))).toContain("환경 점검");
    expect(skillErrorText(new ApiError(429, "GITHUB_RATE_LIMITED", "x", { retryAt: null }))).toContain("한도");
  });
});

describe("스키마의 스킬 칸", () => {
  it("skill-picker 목록 칸은 그리지 못하는 칸이 아니라 스킬 칸으로 읽는다", () => {
    const parsed = parseFormSchema({
      type: "object",
      properties: {
        model: { type: "string" },
        skills: { type: "array", items: { type: "string" }, maxItems: 8, title: "스킬", "x-widget": "skill-picker", "x-skill-stage": "design" },
        other: { type: "array" },
      },
      required: [],
    })!;
    expect(Object.keys(parsed.schema.properties)).toEqual(["model"]);
    expect(parsed.skillFields).toEqual([{ name: "skills", title: "스킬", description: undefined, stage: "design", maxItems: 8, single: false }]);
    expect(parsed.unsupported).toEqual(["other"]);
  });
});

describe("설계 흐름", () => {
  const node = (id: string, type: string) => ({ id, type, typeVersion: 2, params: {}, position: { x: 0, y: 0 } });
  it("수동 시작·AI 설계가 하나씩일 때만", () => {
    expect(designNodeOf([node("t", "trigger.manual"), node("d", "ai.design")])?.id).toBe("d");
    expect(designNodeOf([node("t", "trigger.manual"), node("d", "ai.design"), node("e", "ai.design")])).toBeNull();
    expect(designNodeOf([node("d", "ai.design")])).toBeNull();
  });
});
