import type { RunStatus, RunUsage, StepStatus, Usage } from "@/lib/types";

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

export function formatMs(ms: number | null | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms < 0) return "-";
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds}초`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}분 ${seconds % 60}초`;
  return `${Math.floor(minutes / 60)}시간 ${minutes % 60}분`;
}

/** 입력+출력 토큰(캐시는 따로 보인다). */
export function totalTokens(usage: { inputTokens: number; outputTokens: number } | null | undefined): number {
  return usage ? usage.inputTokens + usage.outputTokens : 0;
}

export function formatTokens(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "-";
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 10_000) return `${Math.round(value / 1000)}K`;
  return value.toLocaleString("en-US");
}

/** 비용은 추정값이다. 일부 단계가 비용을 안 알려 주면(Codex) 뒤에 `+`를 붙인다. */
export function formatCost(costUsd: number | null | undefined, complete = true): string {
  if (typeof costUsd !== "number" || !Number.isFinite(costUsd)) return complete ? "-" : "알 수 없음";
  const text = costUsd > 0 && costUsd < 0.01 ? "<$0.01" : `$${costUsd.toFixed(2)}`;
  return complete ? text : `${text}+`;
}

/** 단계 usage들의 합(서버 `usage_total`과 같은 규칙). 실행 상세가 SSE로 단계를 받을 때마다 다시 센다. */
export function sumUsage(usages: (Usage | null | undefined)[]): RunUsage | null {
  let modelSteps = 0;
  let partialSteps = 0;
  let cost: number | null = null;
  let complete = true;
  const total = { inputTokens: 0, outputTokens: 0, cacheReadInputTokens: 0, cacheCreationInputTokens: 0 };
  for (const usage of usages) {
    if (!usage) continue;
    modelSteps += 1;
    if (usage.partial === true) partialSteps += 1;
    for (const key of Object.keys(total) as (keyof typeof total)[]) {
      const value = usage[key];
      if (typeof value === "number" && Number.isFinite(value)) total[key] += value;
    }
    if (typeof usage.costUsd === "number" && Number.isFinite(usage.costUsd)) cost = (cost ?? 0) + usage.costUsd;
    else complete = false;
  }
  return modelSteps === 0 ? null : { ...total, costUsd: cost, costComplete: complete, modelSteps, partialSteps };
}

export const COST_NOTE =
  "비용은 Claude CLI가 API 가격으로 셈한 추정값입니다. 구독(Pro·Max)으로 쓰면 실제로 내는 돈이 아니고, Codex 단계는 토큰만 셉니다(+ 표시).";

/** 이 화면의 시간대(IANA). 사용량 날짜 묶기와 한도의 하루·한 달 경계에 쓴다(설계 P5 3.3·4.1). */
export function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch {
    return "";
  }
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
  SANDBOX_UNAVAILABLE: "샌드박스를 쓸 수 없음",
  LOOP_LIMIT: "되돌림 상한에 닿음",
  FEEDBACK_UNHANDLED: "지적을 받을 연결 없음",
  CHANGE_EMPTY: "바뀐 파일 없음",
  CHANGE_TOO_LARGE: "변경이 너무 큼",
  CHANGE_FORBIDDEN: "금지된 경로를 바꿈",
  CHECKS_NOT_CONFIGURED: "검사 설정 파일 없음",
  CHECKS_CONFIG_INVALID: "검사 설정 파일이 틀림",
  CHECKS_FAILED_TO_START: "검사를 시작하지 못함",
  SENSITIVE_CHANGE: "민감한 경로 변경",
  SECRET_IN_CHANGE: "변경에 비밀값이 있음",
  MERGE_CONDITIONS_UNMET: "병합 조건이 모자람",
  CI_TIMEOUT: "CI 기다리기 시간 초과",
  FEEDBACK_TIMEOUT: "PR 리뷰 기다리기 시간 초과",
  BUDGET_EXCEEDED: "비용 한도에 닿음",
  INTERNAL: "서버 내부 오류",
};

/** 사용자가 할 일이 분명한 코드의 안내(고정 문구). */
const STEP_ERROR_HINTS: Record<string, string> = {
  CLAUDE_TOO_OLD: `Claude Code ${MIN_CLAUDE_VERSION} 이상이 필요합니다(읽기 전용 실행 옵션 --restricted). 터미널에서 \`claude update\`를 실행한 뒤 다시 실행하세요.`,
  BUDGET_EXCEEDED: "사용량 화면의 한도 칸에서 쓴 양을 보고, 한도를 올리거나 다음 날(달)까지 기다린 뒤 새로 실행하세요.",
  INTERNAL: "예상하지 못한 서버 오류입니다. 자세한 내용은 run.sh를 띄운 터미널의 서버 로그에만 있습니다. 다시 실행해 보고, 되풀이되면 이슈로 알려 주세요(로그의 비밀값은 지우고).",
  MODEL_NOT_CONFIGURED: "claude(또는 codex) CLI를 설치하고 터미널에서 로그인하세요. 환경 점검 화면에서 상태를 볼 수 있습니다.",
  MODEL_AUTH_FAILED: "터미널에서 claude(또는 codex)에 다시 로그인한 뒤 다시 실행하세요.",
  MODEL_RATE_LIMITED: "사용량 한도에 걸렸습니다. 한도가 풀린 뒤 다시 실행하세요.",
  GITHUB_NOT_CONFIGURED: "터미널에서 `gh auth login`을 실행하세요. GH_HOST를 쓴다면 AUTOCO_AGENT_GITHUB_URL의 호스트와 같아야 합니다.",
  INTERRUPTED: "다시 하면 안 되는 단계라 실패로 두었습니다. 새로 실행하세요.",
  SANDBOX_UNAVAILABLE: "환경 점검 화면의 샌드박스 항목을 보세요. Linux는 bubblewrap이 필요하고, Ubuntu 23.10 이상은 README의 \"Linux 샌드박스\"대로 AppArmor 프로필을 더해야 합니다.",
  LOOP_LIMIT: "되돌려 고쳐도 지적이 남았습니다. 마지막 지적은 이 단계의 출력에 있습니다. 흐름의 되돌림 상한을 올리거나 이슈를 나눠 다시 실행하세요.",
  CHECKS_NOT_CONFIGURED: "레포 기본 브랜치에 .autoco-agent.yml을 두세요(검사 명령은 그 파일에서만 읽습니다). README에 예가 있습니다.",
  CHECKS_CONFIG_INVALID: ".autoco-agent.yml 모양을 고쳐 기본 브랜치에 올린 뒤 다시 실행하세요. 덧붙인 글에 틀린 곳이 있습니다.",
  SENSITIVE_CHANGE: "CI 설정·에이전트 설정 같은 민감한 경로가 바뀌었습니다. 앞에 사람 승인을 두거나, 병합은 GitHub에서 직접 하세요.",
  SECRET_IN_CHANGE: "바뀐 내용에 토큰·키가 있어 커밋·push하지 않았습니다. 덧붙인 글에 파일과 종류가 있습니다(값은 보이지 않습니다). 이슈 글이 토큰을 적게 유도했을 수 있으니 이슈를 확인하고, 실제 토큰이 새었다고 보이면 그 토큰을 폐기하세요.",
  MERGE_CONDITIONS_UNMET: "병합하려면 같은 커밋에서 로컬 검사 통과, GitHub 검사 통과, 사람 승인이 모두 있어야 합니다.",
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
