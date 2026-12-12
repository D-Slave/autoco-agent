"use client";

import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { COST_NOTE, formatCost, formatTime, formatTokens, totalTokens } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import { runnerUsageLabel } from "@/lib/runners";
import type { FlowSummary, UsageReport } from "@/lib/types";

export const USAGE_DAYS = [7, 30, 90] as const;
type Days = (typeof USAGE_DAYS)[number];
type Metric = "tokens" | "cost";

export function usageDays(value: string | null): Days {
  const n = Number(value);
  return (USAGE_DAYS as readonly number[]).includes(n) ? (n as Days) : 30;
}

/** 오늘(이 컴퓨터의 시간)을 넣어 N일: N-1일 전 0시부터(UTC ISO). 끝은 서버 기본값(그 시간대의 오늘 끝). */
export function usageFrom(days: number, now: Date = new Date()): string {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (days - 1));
  return start.toISOString().replace(".000Z", "Z");
}

/** 이 화면의 시간대(IANA). 서버가 날짜를 이 시간대로 묶는다(설계 P5 3.3). */
export function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch {
    return "";
  }
}

/** 날짜 칸 이름. 서버가 준 날짜(`YYYY-MM-DD`, 옛 서버는 UTC 0시 ISO)의 월/일. */
export function dayLabel(day: string): string {
  return `${Number(day.slice(5, 7))}/${Number(day.slice(8, 10))}`;
}

function bucketDay(bucket: { date?: string; start: string }): string {
  return bucket.date ?? bucket.start;
}

type Bucket = UsageReport["buckets"][number];

function bucketValue(bucket: Bucket, metric: Metric): number {
  return metric === "tokens" ? totalTokens(bucket) : (bucket.costUsd ?? 0);
}

function bucketText(bucket: Bucket): string {
  return `${dayLabel(bucketDay(bucket))} · 실행 ${bucket.runs} · 토큰 ${formatTokens(totalTokens(bucket))} · 비용 ${formatCost(bucket.costUsd, bucket.costComplete)}`;
}

export function UsageView({ days, flowId }: { days: Days; flowId: string | null }) {
  const api = useApi();
  const router = useRouter();
  const from = useMemo(() => usageFrom(days), [days]);
  const zone = useMemo(() => browserZone(), []);
  const query = new URLSearchParams({ from });
  if (zone) query.set("tz", zone);
  if (flowId) query.set("flowId", flowId);
  const path = `/api/usage?${query.toString()}`;
  const report = useLoad(path, () => api.get<UsageReport>(path));
  const flows = useLoad("flows", () => api.get<{ flows: FlowSummary[] }>("/api/flows"));
  const [metric, setMetric] = useState<Metric>("tokens");
  const [hover, setHover] = useState<number | null>(null);

  const go = (nextDays: Days, nextFlow: string | null) => {
    const params = new URLSearchParams();
    if (nextDays !== 30) params.set("days", String(nextDays));
    if (nextFlow) params.set("flowId", nextFlow);
    const qs = params.toString();
    router.push(qs ? `/usage/?${qs}` : "/usage/");
  };

  const data = report.data;
  const buckets = data?.buckets ?? [];
  const max = Math.max(0, ...buckets.map((b) => bucketValue(b, metric)));
  const shown = hover !== null ? buckets[hover] : null;

  return (
    <main>
      <div className="page-head">
        <h1>사용량</h1>
        <div className="row">
          <label className="inline-field">
            기간
            <select value={days} data-testid="usage-days" onChange={(e) => go(usageDays(e.target.value), flowId)}>
              {USAGE_DAYS.map((d) => (
                <option key={d} value={d}>
                  최근 {d}일
                </option>
              ))}
            </select>
          </label>
          <label className="inline-field">
            흐름
            <select value={flowId ?? ""} data-testid="usage-flow" onChange={(e) => go(days, e.target.value || null)}>
              <option value="">전체</option>
              {flowId && !flows.data?.flows.some((f) => f.id === flowId) && <option value={flowId}>지운 흐름</option>}
              {(flows.data?.flows ?? []).map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>
      <p className="muted small">
        {COST_NOTE} 날짜는 {data?.timezone || "이 컴퓨터"} 시간 기준이고, 모델 단계의 사용량은 그 단계를 시작한 날에 셉니다.
      </p>
      {data && (data.legacyRuns ?? 0) > 0 && (
        <p className="alert alert-info small" data-testid="usage-legacy">
          이 기간의 실행 {data.legacyRuns}개는 사용량을 단계 끝까지 세기 전({data.meterSince ? formatTime(data.meterSince) : "이전 버전"})에
          만들어, 실패·취소된 단계의 사용량이 빠져 있고 Codex 단계의 입력 토큰에 캐시 읽기가 들어 있습니다.
        </p>
      )}
      <ErrorBox error={report.error} onRetry={report.reload} />
      {report.loading && !data && <p className="muted">불러오는 중…</p>}

      {data && (
        <>
          <div className="usage-totals" data-testid="usage-totals">
            <div>
              <span className="muted small">실행</span>
              <strong>{data.totals.runs.toLocaleString()}</strong>
            </div>
            <div>
              <span className="muted small">토큰(입력+출력)</span>
              <strong>{formatTokens(totalTokens(data.totals))}</strong>
            </div>
            <div>
              <span className="muted small">캐시 읽기</span>
              <strong>{formatTokens(data.totals.cacheReadInputTokens)}</strong>
            </div>
            <div>
              <span className="muted small">비용(추정)</span>
              <strong>{formatCost(data.totals.costUsd, data.totals.costComplete)}</strong>
            </div>
          </div>

          <div className="row">
            <h2>날짜별 {metric === "tokens" ? "토큰" : "비용"}</h2>
            <div className="row" role="group" aria-label="막대 값">
              <button type="button" className={`btn${metric === "tokens" ? " btn-primary" : ""}`} aria-pressed={metric === "tokens"} onClick={() => setMetric("tokens")}>
                토큰
              </button>
              <button type="button" className={`btn${metric === "cost" ? " btn-primary" : ""}`} aria-pressed={metric === "cost"} onClick={() => setMetric("cost")}>
                비용
              </button>
            </div>
          </div>
          <p className="small" aria-live="polite" data-testid="usage-hover">
            {shown ? bucketText(shown) : <span className="muted">막대에 마우스를 올리면 그날 값이 보입니다.</span>}
          </p>
          <div className="usage-chart" data-testid="usage-chart" onMouseLeave={() => setHover(null)}>
            {buckets.map((bucket, index) => {
              const value = bucketValue(bucket, metric);
              const height = max > 0 && value > 0 ? Math.max(2, (value / max) * 100) : 0;
              return (
                <div
                  key={bucket.start}
                  className="usage-bar"
                  tabIndex={0}
                  aria-label={bucketText(bucket)}
                  onMouseEnter={() => setHover(index)}
                  onFocus={() => setHover(index)}
                  onBlur={() => setHover(null)}
                >
                  <span style={{ height: `${height}%` }} />
                </div>
              );
            })}
          </div>
          {buckets.length > 0 && (
            <div className="usage-axis muted small">
              <span>{dayLabel(bucketDay(buckets[0]))}</span>
              <span>{dayLabel(bucketDay(buckets[buckets.length - 1]))}</span>
            </div>
          )}

          <details>
            <summary>날짜별 표</summary>
            <table className="table" data-testid="usage-days-table">
              <thead>
                <tr>
                  <th>날짜</th>
                  <th className="num">실행</th>
                  <th className="num">입력 토큰</th>
                  <th className="num">출력 토큰</th>
                  <th className="num">비용(추정)</th>
                </tr>
              </thead>
              <tbody>
                {buckets.map((b) => (
                  <tr key={b.start}>
                    <td>{b.start.slice(0, 10)}</td>
                    <td className="num">{b.runs}</td>
                    <td className="num">{b.inputTokens.toLocaleString()}</td>
                    <td className="num">{b.outputTokens.toLocaleString()}</td>
                    <td className="num">{formatCost(b.costUsd, b.costComplete)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>

          <h2>흐름별</h2>
          {data.byFlow.length === 0 ? (
            <p className="muted">이 기간에 실행이 없습니다.</p>
          ) : (
            <table className="table" data-testid="usage-flows">
              <thead>
                <tr>
                  <th>흐름</th>
                  <th className="num">실행</th>
                  <th className="num">입력 토큰</th>
                  <th className="num">출력 토큰</th>
                  <th className="num">비용(추정)</th>
                </tr>
              </thead>
              <tbody>
                {data.byFlow.map((f) => (
                  <tr key={f.flowId}>
                    <td>
                      <GuardedLink href={`/runs/?flowId=${encodeURIComponent(f.flowId)}`}>{f.flowName}</GuardedLink>
                    </td>
                    <td className="num">{f.runs}</td>
                    <td className="num">{f.inputTokens.toLocaleString()}</td>
                    <td className="num">{f.outputTokens.toLocaleString()}</td>
                    <td className="num">{formatCost(f.costUsd, f.costComplete)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          <h2>실행기·모델별</h2>
          {(data.byRunner ?? []).length === 0 ? (
            <p className="muted">이 기간에 모델 단계가 없습니다.</p>
          ) : (
            <table className="table" data-testid="usage-runners">
              <thead>
                <tr>
                  <th>실행기</th>
                  <th>모델</th>
                  <th className="num">단계</th>
                  <th className="num">입력 토큰</th>
                  <th className="num">출력 토큰</th>
                  <th className="num">비용(추정)</th>
                </tr>
              </thead>
              <tbody>
                {(data.byRunner ?? []).map((r) => {
                  const label = runnerUsageLabel(r.runner, r.model);
                  return (
                    <tr key={`${r.runner ?? ""}\u0000${r.model ?? ""}`} data-runner={r.runner ?? ""}>
                      <td>{label.runner}</td>
                      <td>{r.model ? <code>{label.model}</code> : <span className="muted">{label.model}</span>}</td>
                      <td className="num">{r.steps}</td>
                      <td className="num">{r.inputTokens.toLocaleString()}</td>
                      <td className="num">{r.outputTokens.toLocaleString()}</td>
                      <td className="num">{formatCost(r.costUsd, r.costComplete)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}

          <h2>노드 종류별</h2>
          {data.byNodeType.length === 0 ? (
            <p className="muted">이 기간에 모델 단계가 없습니다.</p>
          ) : (
            <table className="table" data-testid="usage-node-types">
              <thead>
                <tr>
                  <th>노드 종류</th>
                  <th className="num">단계</th>
                  <th className="num">입력 토큰</th>
                  <th className="num">출력 토큰</th>
                  <th className="num">비용(추정)</th>
                </tr>
              </thead>
              <tbody>
                {data.byNodeType.map((t) => (
                  <tr key={t.nodeType}>
                    <td>
                      <code>{t.nodeType}</code>
                    </td>
                    <td className="num">{t.steps}</td>
                    <td className="num">{t.inputTokens.toLocaleString()}</td>
                    <td className="num">{t.outputTokens.toLocaleString()}</td>
                    <td className="num">{formatCost(t.costUsd, t.costComplete)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </main>
  );
}
