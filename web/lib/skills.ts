// 스킬·설계 화면 도우미(docs/specs/2026-12-06-design-page-api.md). 스킬 이름·설명·내용은 신뢰하지 않는 글이라 텍스트로만 그린다.

import { ApiError, errorText } from "@/lib/api";
import { formatTime } from "@/lib/format";
import type { GraphNode, Skill, SkillSourceKind, SkillStage, SkippedReason } from "@/lib/types";

/** 노드 하나에 붙일 수 있는 스킬 수(서버 `MAX_SKILLS_PER_NODE`). */
export const MAX_SKILLS = 8;
/** 실행 한 번에 붙는 추가 스킬 합계 상한(서버 `RUN_SIZE`). 화면은 미리 경고만 하고 서버가 다시 센다. */
export const MAX_RUN_SKILL_BYTES = 256 * 1024;
export const SKILL_ID_PATTERN = /^[0-9a-f]{32}$/;
export const REPO_PATTERN = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})\/[A-Za-z0-9._-]{1,100}$/;

export const SOURCE_KIND_LABELS: Record<SkillSourceKind, string> = {
  BUILTIN: "내장",
  UPLOAD: "내 파일",
  LOCAL_CLAUDE: "내 Claude 스킬",
  GITHUB: "GitHub",
  MARKETPLACE: "마켓플레이스",
};

export const STAGE_LABELS: Record<SkillStage, string> = {
  design: "설계",
  implement: "구현",
  review: "리뷰",
  test: "테스트",
};

/** 쓰기·명령 실행 단계: 외부 스킬은 이 단계를 신뢰해야 고를 수 있다(설계 페이지 7장, P1 5.2). */
export const TRUST_STAGES: readonly SkillStage[] = ["implement", "test"];

const EXTERNAL_KINDS: readonly SkillSourceKind[] = ["GITHUB", "MARKETPLACE", "LOCAL_CLAUDE"];

/** 사용자가 직접 넣지 않은 스킬(모델 지시문이 된다는 안내·Codex 경고 대상). */
export function isExternal(skill: Pick<Skill, "sourceKind">): boolean {
  return EXTERNAL_KINDS.includes(skill.sourceKind);
}

export function kindLabel(kind: string): string {
  return (SOURCE_KIND_LABELS as Record<string, string>)[kind] ?? kind;
}

export function shortSha(sha: string | null | undefined): string {
  return typeof sha === "string" && sha.length >= 7 ? sha.slice(0, 7) : "";
}

/** 출처 한 줄: "GitHub · octo/skills@a1b2c3d", "내 Claude 스킬 · good" 등. */
export function sourceText(skill: Pick<Skill, "sourceKind" | "source">): string {
  const { sourceKind, source } = skill;
  const parts = [kindLabel(sourceKind)];
  if ((sourceKind === "GITHUB" || sourceKind === "MARKETPLACE") && source.repo) {
    const sha = shortSha(source.commitSha);
    parts.push(sha ? `${source.repo}@${sha}` : source.repo);
  } else if (sourceKind === "LOCAL_CLAUDE" && source.name) {
    parts.push(source.name);
  }
  return parts.join(" · ");
}

/** 받은(가져온·올린) 시각. */
export function receivedAt(skill: Pick<Skill, "source" | "createdAt">): string {
  const s = skill.source;
  return formatTime(s.fetchedAt ?? s.importedAt ?? s.uploadedAt ?? skill.createdAt);
}

const SKIP_REASONS: Record<string, string> = {
  NOT_MARKDOWN: ".md가 아님",
  HIDDEN: "숨김 파일·폴더",
  NOT_REGULAR: "링크·서브모듈 등",
  TOO_DEEP: "폴더가 너무 깊음",
  INVALID_PATH: "경로 모양이 맞지 않음",
};

export function skipReasonText(reason: SkippedReason): string {
  return SKIP_REASONS[reason] ?? reason;
}

const INVALID_RULES: Record<string, string> = {
  PATH: "경로 모양이 맞지 않습니다",
  HIDDEN: "숨김 파일·폴더는 받지 않습니다",
  EXTENSION: ".md 파일만 받습니다",
  DUPLICATE: "대소문자만 다른 같은 경로가 있습니다",
  SKILL_MD_MISSING: "맨 위 폴더에 SKILL.md가 있어야 합니다",
  NUL: "글 파일이 아닙니다(NUL 글자)",
  ENCODING: "UTF-8 글이 아닙니다",
  FRONTMATTER: "SKILL.md 머리말(YAML)이 틀렸습니다",
  NAME: "스킬 이름을 정할 수 없습니다",
};

const SIZE_RULES: Record<string, string> = {
  FILE_SIZE: "파일 하나가 64KB를 넘습니다",
  SKILL_SIZE: "스킬 하나가 256KB를 넘습니다",
  FILE_COUNT: "스킬 하나의 파일이 20개를 넘습니다",
  RUN_SIZE: "실행 한 번에 붙는 추가 스킬 합계가 256KB를 넘습니다",
};

const UNAVAILABLE_REASONS: Record<string, string> = {
  MISSING: "지워졌습니다",
  DISABLED: "꺼져 있습니다",
  STAGE: "설계 단계에 쓸 수 없습니다",
  UNTRUSTED: "이 단계에 쓰려면 신뢰 확인이 필요합니다",
};

function extraString(error: ApiError, key: string): string | null {
  const value = error.extra[key];
  return typeof value === "string" ? value : null;
}

/** 스킬·GitHub 오류를 사용자 문구로. 서버 문구는 고정 문구라 규칙 이름만 풀어 덧붙인다. */
export function skillErrorText(error: unknown): string {
  if (!(error instanceof ApiError)) return errorText(error);
  const rule = extraString(error, "rule");
  switch (error.code) {
    case "SKILL_INVALID":
      return rule && INVALID_RULES[rule] ? `${error.message}: ${INVALID_RULES[rule]}` : error.message;
    case "SKILL_TOO_LARGE":
      return rule && SIZE_RULES[rule] ? `${error.message}: ${SIZE_RULES[rule]}` : error.message;
    case "SKILL_CONTENT_CHANGED":
      return "미리 보기 뒤에 내용이 바뀌었습니다. 다시 미리 보고 설치하세요";
    case "GITHUB_UNAVAILABLE":
      return "gh가 없거나 로그인돼 있지 않습니다. ‘환경 점검’에서 확인하세요";
    case "GITHUB_RATE_LIMITED": {
      const retryAt = extraString(error, "retryAt");
      return retryAt ? `GitHub 호출 한도를 넘었습니다. ${formatTime(retryAt)} 뒤에 다시 하세요` : "GitHub 호출 한도를 넘었습니다. 잠시 뒤 다시 하세요";
    }
    case "SKILL_UNAVAILABLE": {
      const reason = extraString(error, "reason");
      const index = error.extra.index;
      const position = typeof index === "number" ? `${index + 1}번째 스킬이 ` : "고른 스킬이 ";
      return `${position}${(reason && UNAVAILABLE_REASONS[reason]) ?? "지금 쓸 수 없습니다"}. 목록에서 빼고 다시 하세요`;
    }
    default:
      return error.message;
  }
}

// ── 스킬 고르기(순서 의미 있음, 내장은 늘 맨 앞이라 목록에 넣지 않는다)

export function addSkill(list: string[], id: string): string[] {
  if (list.includes(id) || list.length >= MAX_SKILLS) return list;
  return [...list, id];
}

export function removeSkill(list: string[], id: string): string[] {
  return list.filter((x) => x !== id);
}

export function moveSkill(list: string[], index: number, delta: -1 | 1): string[] {
  const target = index + delta;
  if (index < 0 || index >= list.length || target < 0 || target >= list.length) return list;
  const next = [...list];
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}

/** 저장된 params(신뢰하지 않음)의 스킬 id 목록. 모양이 틀린 값·중복·내장은 뺀다. */
export function skillIdsFrom(value: unknown, builtinIds: ReadonlySet<string> = new Set()): string[] {
  if (!Array.isArray(value)) return [];
  const out: string[] = [];
  for (const item of value) {
    if (typeof item === "string" && SKILL_ID_PATTERN.test(item) && !builtinIds.has(item) && !out.includes(item)) out.push(item);
  }
  return out.slice(0, MAX_SKILLS);
}

export interface SkillSelection {
  /** 지금 고를 수 있는(켜짐·그 단계) 스킬, 고른 순서대로 */
  chosen: Skill[];
  /** 고른 id 중 지금 쓸 수 없는 것(지워짐·꺼짐·단계 아님) */
  missing: string[];
  totalSize: number;
  noLicense: Skill[];
  external: Skill[];
}

/** 이 단계에서 쓰려면 신뢰 확인이 더 필요한지(외부 스킬 + 쓰기 단계 + 아직 신뢰 안 함). */
export function needsTrust(skill: Skill, stage: SkillStage): boolean {
  return TRUST_STAGES.includes(stage) && isExternal(skill) && !skill.trustedStages.includes(stage);
}

/** SKILL_UNAVAILABLE의 이유(P4 API 2장). */
export const SKILL_REASON_TEXT = {
  MISSING: "스킬이 없습니다(지워졌거나 아직 고르지 않음)",
  DISABLED: "꺼진 스킬입니다",
  STAGE: "이 단계에 쓰는 스킬이 아닙니다",
  UNTRUSTED: "외부 스킬이라 이 단계 신뢰를 켜야 합니다(스킬 상세)",
} as const;

/** 줄에 끼운 스킬을 그 단계 AI 작업 노드가 쓸 수 없는 이유(서버 `unavailable_reason`과 같은 순서), 쓸 수 있으면 null. */
export function stageProblem(skill: Skill | undefined, stage: SkillStage): keyof typeof SKILL_REASON_TEXT | null {
  if (!skill) return "MISSING";
  if (!skill.enabled) return "DISABLED";
  if (!skill.stages.includes(stage)) return "STAGE";
  if (needsTrust(skill, stage)) return "UNTRUSTED";
  return null;
}

export function usable(skill: Skill, stage: SkillStage): boolean {
  return skill.enabled && !skill.builtin && skill.stages.includes(stage) && !needsTrust(skill, stage);
}

export function describeSelection(ids: string[], skills: Skill[], stage: SkillStage): SkillSelection {
  const byId = new Map(skills.map((s) => [s.id, s]));
  const chosen: Skill[] = [];
  const missing: string[] = [];
  for (const id of ids) {
    const skill = byId.get(id);
    if (skill && usable(skill, stage)) chosen.push(skill);
    else missing.push(id);
  }
  return {
    chosen,
    missing,
    totalSize: chosen.reduce((sum, s) => sum + s.totalSize, 0),
    noLicense: chosen.filter((s) => s.license === null),
    external: chosen.filter(isExternal),
  };
}

// ── 파일 올리기: 브라우저가 고른 파일을 글로 읽는다. `.md`가 아닌 파일은 읽지 않고 "받지 않음"으로만 보인다.

export interface PickedFile {
  path: string;
  file: Blob;
}

export interface UploadPlan {
  files: PickedFile[];
  skipped: { path: string; reason: SkippedReason }[];
}

/** 파일 선택(폴더째 고르면 webkitRelativePath)을 올릴 것과 받지 않을 것으로 나눈다. */
export function planUpload(picked: PickedFile[]): UploadPlan {
  const files: PickedFile[] = [];
  const skipped: UploadPlan["skipped"] = [];
  for (const item of picked) {
    const path = item.path.replace(/\\/g, "/");
    const segments = path.split("/");
    if (segments.some((s) => s.startsWith("."))) skipped.push({ path, reason: "HIDDEN" });
    else if (!path.toLowerCase().endsWith(".md")) skipped.push({ path, reason: "NOT_MARKDOWN" });
    else files.push({ path, file: item.file });
  }
  return { files, skipped };
}

export function pickedFrom(list: FileList | File[]): PickedFile[] {
  return Array.from(list).map((file) => ({
    path: (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name,
    file,
  }));
}

export function readText(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => reject(new Error("파일을 읽지 못했습니다"));
    reader.readAsText(blob, "utf-8");
  });
}

export async function readUpload(files: PickedFile[]): Promise<{ path: string; content: string }[]> {
  return Promise.all(files.map(async (f) => ({ path: f.path, content: await readText(f.file) })));
}

// ── 설계 흐름: trigger.manual·ai.design을 하나씩 가진 흐름만 고를 수 있다.

export function designNodeOf(nodes: GraphNode[]): GraphNode | null {
  const triggers = nodes.filter((n) => n.type === "trigger.manual");
  const designs = nodes.filter((n) => n.type === "ai.design");
  return triggers.length === 1 && designs.length === 1 ? designs[0] : null;
}

export function stringParam(params: Record<string, unknown>, key: string, fallback = ""): string {
  const value = params[key];
  return typeof value === "string" ? value : fallback;
}

/** 설계 문서 경로 틀 검사(서버 4장 규칙과 같게). 문제가 없으면 null. */
export function docPathProblem(value: string): string | null {
  if (value === "") return "필수 칸입니다";
  if (value.length > 200) return "200자 이하여야 합니다";
  if (!/^[A-Za-z0-9._/{}-]+$/.test(value)) return "영문·숫자와 . _ / { } - 만 쓸 수 있습니다";
  if (value.startsWith("/")) return "레포 안 상대 경로여야 합니다";
  const segments = value.split("/");
  if (segments.some((s) => s === "" || s === "." || s === ".." || s.startsWith("."))) return "빈 조각·..·숨김 폴더는 쓸 수 없습니다";
  const placeholders = value.match(/\{[^}]*\}/g) ?? [];
  if (placeholders.some((p) => p !== "{date}" && p !== "{number}")) return "{date}·{number}만 쓸 수 있습니다";
  if (/[{}]/.test(value.replace(/\{date\}|\{number\}/g, ""))) return "중괄호는 {date}·{number}에만 씁니다";
  if (!value.endsWith(".md")) return ".md로 끝나야 합니다";
  return null;
}
