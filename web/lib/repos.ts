// 레포 등록(P4 설계 4장, API 5장) 화면 도우미.

import type { Repo, RepoCheckResult } from "@/lib/types";

/** 서버 `REPO_PATTERN`과 같은 owner/name 모양. */
const REPO_RE = /^[A-Za-z0-9][A-Za-z0-9-]{0,38}\/[A-Za-z0-9_.-]{1,100}$/;

export function validRepo(value: string): boolean {
  const name = value.split("/")[1] ?? "";
  return REPO_RE.test(value) && name !== "." && name !== ".." && !value.endsWith(".git");
}

/** 등록한 레포 중 이름이 같은 것(대소문자 무시). */
export function findRepo(repos: Repo[], value: string): Repo | undefined {
  const lower = value.trim().toLowerCase();
  return repos.find((r) => r.repo.toLowerCase() === lower);
}

/** 레포 고르는 칸 아래 한 줄: 직접 입력한 레포가 목록에 없으면 등록을 권한다. */
export function shouldOfferRegister(repos: Repo[] | undefined, value: unknown): value is string {
  return repos !== undefined && typeof value === "string" && validRepo(value.trim()) && findRepo(repos, value) === undefined;
}

type Check = RepoCheckResult["checks"][number];

/** 점검 줄의 표시. 로컬 검사 설정 줄은 다름·로컬만을 경고로 보인다(passed null이지만 할 일이 있음). */
export function checkMark(check: Pick<Check, "passed" | "state">): { text: string; tone: string } {
  if (check.passed === true) return { text: "통과", tone: "tone-ok" };
  if (check.passed === false) return { text: "안 됨", tone: "tone-bad" };
  if (check.state === "differs" || check.state === "localOnly") return { text: "확인", tone: "tone-warn" };
  if (check.state === "missing" || check.state === "unreadable") return { text: "없음", tone: "tone-muted" };
  return { text: "보지 않음", tone: "tone-muted" };
}

/** 표에 보일 마지막 점검. */
export function lastCheckText(repo: Pick<Repo, "lastCheckedAt" | "lastPassed">): { text: string; tone: string } {
  if (!repo.lastCheckedAt) return { text: "점검 안 함", tone: "tone-muted" };
  return repo.lastPassed ? { text: "쓸 수 있음", tone: "tone-ok" } : { text: "고칠 것이 있음", tone: "tone-bad" };
}

/** 폴더 경로를 홈 기준 `~/…`로 짧게. */
export function shortPath(path: string, home: string | null | undefined): string {
  if (!home) return path;
  if (path === home) return "~";
  return path.startsWith(`${home}/`) ? `~/${path.slice(home.length + 1)}` : path;
}
