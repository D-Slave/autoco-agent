import type { RunStatus, StepStatus } from "@/lib/types";

export const RUN_STATUS_LABELS: Record<RunStatus, string> = {
  QUEUED: "대기열",
  RUNNING: "실행 중",
  WAITING_HUMAN: "승인 대기",
  SUCCEEDED: "성공",
  FAILED: "실패",
  CANCELLED: "취소됨",
  REJECTED: "반려됨",
};

export const STEP_STATUS_LABELS: Record<StepStatus, string> = {
  PENDING: "대기",
  RUNNING: "실행 중",
  WAITING_HUMAN: "승인 대기",
  SUCCEEDED: "성공",
  FAILED: "실패",
  CANCELLED: "취소됨",
  SKIPPED: "건너뜀",
  REJECTED: "반려됨",
};

/** 상태 → 색 이름(CSS `.status-<tone>`). */
export type Tone = "neutral" | "info" | "warn" | "ok" | "bad" | "muted";

const TONES: Record<string, Tone> = {
  QUEUED: "neutral",
  PENDING: "neutral",
  RUNNING: "info",
  WAITING_HUMAN: "warn",
  SUCCEEDED: "ok",
  FAILED: "bad",
  REJECTED: "bad",
  CANCELLED: "muted",
  SKIPPED: "muted",
};

export function toneOf(status: string): Tone {
  return TONES[status] ?? "neutral";
}

export function statusLabel(status: string): string {
  return (RUN_STATUS_LABELS as Record<string, string>)[status] ?? (STEP_STATUS_LABELS as Record<string, string>)[status] ?? status;
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "-";
  return date.toLocaleString("ko-KR", { hour12: false });
}

export function formatDuration(startIso: string | null, endIso: string | null, now: number = Date.now()): string {
  if (!startIso) return "-";
  const start = new Date(startIso).getTime();
  const end = endIso ? new Date(endIso).getTime() : now;
  if (Number.isNaN(start) || Number.isNaN(end)) return "-";
  const seconds = Math.max(0, Math.round((end - start) / 1000));
  if (seconds < 60) return `${seconds}초`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}분 ${seconds % 60}초`;
  return `${Math.floor(minutes / 60)}시간 ${minutes % 60}분`;
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "-";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${unit === 0 ? value : value.toFixed(1)} ${units[unit]}`;
}

/** 서버가 준 URL을 링크로 써도 되는지(https만). 아니면 글로만 보인다. */
export function safeHttpsUrl(value: unknown): string | null {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" ? url.toString() : null;
  } catch {
    return null;
  }
}

/** claude CLI 최소 버전(서버 `MIN_CLAUDE_VERSION`과 같게 둔다. `--restricted` 지원). */
export const MIN_CLAUDE_VERSION = "2.1.248";

/** 단계 오류 코드 → 짧은 한국어 제목(계약 4.1 `errorCode`). 모르는 코드는 null. */
const STEP_ERROR_TITLES: Record<string, string> = {
  INTERRUPTED: "서버 재시작으로 중단됨",
  TIMEOUT: "시간 초과",
  CANCELLED: "취소됨",
  INVALID_INPUT: "입력이 올바르지 않음",
  NODE_FAILED: "노드 실패",
  MODEL_NOT_CONFIGURED: "모델 CLI 없음",
  CLAUDE_TOO_OLD: "Claude Code 버전이 낮음",
  MODEL_AUTH_FAILED: "모델 로그인 필요",
  MODEL_RATE_LIMITED: "모델 사용량 한도",
  MODEL_FAILED: "모델 실행 실패",
  MODEL_TOOL_VIOLATION: "허용하지 않은 도구 사용",
  INVALID_OUTPUT: "모델 결과 모양이 틀림",
  GITHUB_NOT_CONFIGURED: "GitHub 설정 필요",
  GITHUB_FAILED: "GitHub 요청 실패",
  GIT_FAILED: "git 실패",
  INTERNAL: "서버 내부 오류",
};

/** 사용자가 할 일이 분명한 코드의 안내(고정 문구). */
const STEP_ERROR_HINTS: Record<string, string> = {
  CLAUDE_TOO_OLD: `Claude Code ${MIN_CLAUDE_VERSION} 이상이 필요합니다(읽기 전용 실행 옵션 --restricted). 터미널에서 \`claude update\`를 실행한 뒤 다시 실행하세요.`,
  INTERNAL: "예상하지 못한 서버 오류입니다. 자세한 내용은 run.sh를 띄운 터미널의 서버 로그에만 있습니다. 다시 실행해 보고, 되풀이되면 이슈로 알려 주세요(로그의 비밀값은 지우고).",
  MODEL_NOT_CONFIGURED: "claude(또는 codex) CLI를 설치하고 터미널에서 로그인하세요. 환경 점검 화면에서 상태를 볼 수 있습니다.",
  MODEL_AUTH_FAILED: "터미널에서 claude(또는 codex)에 다시 로그인한 뒤 다시 실행하세요.",
  MODEL_RATE_LIMITED: "사용량 한도에 걸렸습니다. 한도가 풀린 뒤 다시 실행하세요.",
  GITHUB_NOT_CONFIGURED: "터미널에서 `gh auth login`을 실행하세요. GH_HOST를 쓴다면 AUTOCO_AGENT_GITHUB_URL의 호스트와 같아야 합니다.",
  INTERRUPTED: "다시 하면 안 되는 단계라 실패로 두었습니다. 새로 실행하세요.",
};

export function stepErrorTitle(code: string | null | undefined): string | null {
  return code ? (STEP_ERROR_TITLES[code] ?? null) : null;
}

export function stepErrorHint(code: string | null | undefined): string | null {
  return code ? (STEP_ERROR_HINTS[code] ?? null) : null;
}

/** 환경 점검의 버전 상태 글(`outdated`). */
export function outdatedText(value: boolean | null): string {
  if (value === true) return "오래됨";
  if (value === false) return "최신";
  return "-";
}

/** `outdated`가 true인데 서버 안내가 없을 때 쓰는 안내. */
export const CLAUDE_OUTDATED_HINT = `Claude Code가 너무 오래됐습니다(${MIN_CLAUDE_VERSION} 이상 필요). 터미널에서 \`claude update\`를 실행하세요`;
