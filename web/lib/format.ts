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
