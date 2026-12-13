// 비용 한도(설계 P5 4장, API 계약 4~5장): 응답 모양, 한도 창 값 바꾸기, 막대 수준.

import { ApiError, isRecord } from "@/lib/api";

export type LimitScope = "run" | "day" | "month";
export type LimitMeasure = "costUsd" | "tokens";

export const LIMIT_SCOPES: readonly LimitScope[] = ["run", "day", "month"];
export const SCOPE_NAMES: Record<LimitScope, string> = { run: "실행 한 번", day: "하루", month: "한 달" };
export const MEASURE_NAMES: Record<LimitMeasure, string> = { costUsd: "비용", tokens: "토큰" };

export const MAX_COST_USD = 1_000_000;
export const MAX_TOKENS = 1_000_000_000_000;
export const DEFAULT_WARN_AT = 0.8;

export interface LimitPair {
  costUsd: number | null;
  tokens: number | null;
}

export interface UsageLimits {
  timezone: string | null;
  run: LimitPair;
  day: LimitPair;
  month: LimitPair;
  warnAt: number;
}

export interface UsedWindow {
  costUsd: number;
  tokens: number;
  /** 비용을 모르는 모델 단계 수(Codex·도중까지 센 단계): 비용 한도가 세지 못한다 */
  unknownCostSteps: number;
  start: string;
  end: string;
}

export interface Breach {
  scope: LimitScope;
  measure: LimitMeasure;
  limit: number;
  used: number;
  /** 서버가 만든 글("하루 비용 한도 $5.00 중 $5.12") */
  detail?: string;
}

export interface LimitsReport {
  limits: UsageLimits;
  version: number;
  timezone: string;
  used: { day: UsedWindow; month: UsedWindow };
  exceeded: Breach | null;
}

/** 한도로 세는 토큰: 입력 + 출력 + 캐시 쓰기(캐시 읽기는 뺀다, 설계 P5 11장 3). */
export function limitTokens(usage: { inputTokens: number; outputTokens: number; cacheCreationInputTokens?: number } | null | undefined): number {
  if (!usage) return 0;
  return usage.inputTokens + usage.outputTokens + (usage.cacheCreationInputTokens ?? 0);
}

export function formatAmount(measure: LimitMeasure, value: number): string {
  return measure === "costUsd" ? `$${value.toFixed(2)}` : Math.round(value).toLocaleString("en-US");
}

/** 서버 `Breach.text()`와 같은 글. 서버가 준 `detail`이 있으면 그것을 쓴다. */
export function breachText(breach: Breach): string {
  if (breach.detail) return breach.detail;
  return `${SCOPE_NAMES[breach.scope]} ${MEASURE_NAMES[breach.measure]} 한도 ${formatAmount(breach.measure, breach.limit)} 중 ${formatAmount(breach.measure, breach.used)}`;
}

export type MeterLevel = "ok" | "warn" | "over";

/** 닿음은 `used >= limit`(서버와 같다), 알림 기준은 `used >= limit × warnAt`. */
export function meterLevel(used: number, limit: number, warnAt: number): MeterLevel {
  if (used >= limit) return "over";
  if (used >= limit * warnAt) return "warn";
  return "ok";
}

export function hasAnyLimit(limits: UsageLimits): boolean {
  return LIMIT_SCOPES.some((scope) => limits[scope].costUsd !== null || limits[scope].tokens !== null);
}

/** 시작 오류가 한도 때문이면 닿은 한도(409 BUDGET_EXCEEDED의 `limit`·`detail`). */
export function budgetBreachOf(error: unknown): Breach | null {
  if (!(error instanceof ApiError) || error.code !== "BUDGET_EXCEEDED") return null;
  const limit = error.extra.limit;
  const detail = typeof error.extra.detail === "string" ? error.extra.detail : undefined;
  if (isRecord(limit) && typeof limit.scope === "string" && typeof limit.measure === "string") {
    return {
      scope: limit.scope as LimitScope,
      measure: limit.measure as LimitMeasure,
      limit: Number(limit.limit),
      used: Number(limit.used),
      detail,
    };
  }
  return detail ? { scope: "day", measure: "costUsd", limit: 0, used: 0, detail } : null;
}

// ---- 한도 창 ----

/** 한도 창의 칸 값(글자 그대로). 빈 칸은 한도 없음. */
export interface LimitsForm {
  run: { costUsd: string; tokens: string };
  day: { costUsd: string; tokens: string };
  month: { costUsd: string; tokens: string };
  /** 알림 기준(%) */
  warnPercent: string;
}

export interface LimitsBody {
  version: number;
  timezone?: string;
  run: LimitPair;
  day: LimitPair;
  month: LimitPair;
  warnAt: number;
}

export function toForm(limits: UsageLimits): LimitsForm {
  const pair = (p: LimitPair) => ({
    costUsd: p.costUsd === null ? "" : String(p.costUsd),
    tokens: p.tokens === null ? "" : String(p.tokens),
  });
  return {
    run: pair(limits.run),
    day: pair(limits.day),
    month: pair(limits.month),
    warnPercent: String(Math.round(limits.warnAt * 100)),
  };
}

/** 칸 이름: `day.costUsd`, `warnAt`(서버 422의 fields와 같은 모양). */
export type FormErrors = Record<string, string>;

function parseCost(text: string): { value: number | null; error?: string } {
  const trimmed = text.trim().replace(/^\$/, "").replace(/,/g, "");
  if (trimmed === "") return { value: null };
  const value = Number(trimmed);
  if (!Number.isFinite(value) || value <= 0) return { value: null, error: "0보다 큰 금액(달러)을 넣거나 비우세요" };
  if (value > MAX_COST_USD) return { value: null, error: "1,000,000달러까지 넣을 수 있습니다" };
  const rounded = Math.round(value * 100) / 100;
  if (rounded <= 0) return { value: null, error: "0.01달러 이상을 넣으세요" };
  return { value: rounded };
}

function parseTokens(text: string): { value: number | null; error?: string } {
  const trimmed = text.trim().replace(/[,_\s]/g, "");
  if (trimmed === "") return { value: null };
  if (!/^\d+$/.test(trimmed)) return { value: null, error: "1 이상의 정수를 넣거나 비우세요" };
  const value = Number(trimmed);
  if (value < 1) return { value: null, error: "1 이상의 정수를 넣거나 비우세요" };
  if (value > MAX_TOKENS) return { value: null, error: "1조(10¹²)까지 넣을 수 있습니다" };
  return { value };
}

/** 칸 값을 PUT 본문으로. 틀린 칸이 있으면 errors에 담는다. */
export function fromForm(form: LimitsForm, version: number, timezone: string): { body: LimitsBody; errors: FormErrors } {
  const errors: FormErrors = {};
  const pair = (scope: LimitScope): LimitPair => {
    const cost = parseCost(form[scope].costUsd);
    const tokens = parseTokens(form[scope].tokens);
    if (cost.error) errors[`${scope}.costUsd`] = cost.error;
    if (tokens.error) errors[`${scope}.tokens`] = tokens.error;
    return { costUsd: cost.value, tokens: tokens.value };
  };
  const run = pair("run");
  const day = pair("day");
  const month = pair("month");
  let warnAt = DEFAULT_WARN_AT;
  const percentText = form.warnPercent.trim().replace(/%$/, "");
  const percent = Number(percentText);
  if (percentText === "" || !Number.isInteger(percent) || percent < 50 || percent > 100) {
    errors.warnAt = "50에서 100 사이의 정수(%)를 넣으세요";
  } else {
    warnAt = percent / 100;
  }
  const body: LimitsBody = { version, run, day, month, warnAt };
  if (timezone) body.timezone = timezone;
  return { body, errors };
}
