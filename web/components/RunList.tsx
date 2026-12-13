"use client";

import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox, StatusBadge } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { COST_NOTE, formatCost, formatDuration, formatMs, formatTime, formatTokens, RUN_STATUS_LABELS, totalTokens } from "@/lib/format";
import { EXAMPLE_FLOW_NAME } from "@/lib/graph";
import { useInterval, useLoad } from "@/lib/hooks";
import { isTerminalRun, type FlowSummary, type RunPage, type RunStatus, type RunSummary } from "@/lib/types";

const STATUSES = Object.keys(RUN_STATUS_LABELS) as RunStatus[];

export const PERIODS = { today: "오늘", "7d": "7일", "30d": "30일" } as const;
export type PeriodKey = keyof typeof PERIODS;

export function isPeriod(value: string | null): value is PeriodKey {
  return value !== null && Object.hasOwn(PERIODS, value);
}

/** 기간의 시작(UTC ISO). 오늘은 이 컴퓨터 시간의 0시부터. */
export function periodStart(period: PeriodKey, now: Date = new Date()): string {
  if (period === "today") {
    const start = new Date(now);
    start.setHours(0, 0, 0, 0);
    return start.toISOString();
  }
  const days = period === "7d" ? 7 : 30;
  return new Date(now.getTime() - days * 86_400_000).toISOString();
}

function isRunStatus(value: string | null): value is RunStatus {
  return value !== null && (STATUSES as string[]).includes(value);
}

function inputsText(inputs: Record<string, unknown>): string {
  const repo = typeof inputs.repo === "string" ? inputs.repo : "";
  const issue = typeof inputs.issue === "number" ? `#${inputs.issue}` : "";
  return [repo, issue].filter(Boolean).join(" ") || "-";
}

interface Filters {
  flowId: string | null;
  status: RunStatus | null;
  period: PeriodKey | null;
}

export function RunList({ flowId, status, period }: { flowId: string | null; status: string | null; period?: string | null }) {
  const api = useApi();
  const router = useRouter();
  const statusFilter = isRunStatus(status) ? status : null;
  const periodFilter = isPeriod(period ?? null) ? (period as PeriodKey) : null;
  // 기간의 시작은 거르기를 바꿀 때만 다시 셈한다(4초마다 다시 부를 때 주소가 바뀌지 않게)
  const from = useMemo(() => (periodFilter ? periodStart(periodFilter) : null), [periodFilter]);
  const query = new URLSearchParams({ limit: "50" });
  if (flowId) query.set("flowId", flowId);
  if (statusFilter) query.set("status", statusFilter);
  if (from) query.set("from", from);
  const path = `/api/runs?${query.toString()}`;
  const runs = useLoad(path, () => api.get<RunPage>(path));
  const flows = useLoad("flows", () => api.get<{ flows: FlowSummary[] }>("/api/flows"));

  // 더 보기로 붙인 뒤쪽 쪽들(거르기가 바뀌면 비운다)
  const [older, setOlder] = useState<{ path: string; runs: RunSummary[]; cursor: string | null } | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<unknown>(null);
  const extra = older?.path === path ? older : null;
  const first = runs.data?.runs ?? [];
  const firstIds = new Set(first.map((r) => r.id));
  const list = [...first, ...(extra?.runs ?? []).filter((r) => !firstIds.has(r.id))];
  const nextCursor = extra ? extra.cursor : (runs.data?.nextCursor ?? null);
  const active = first.some((r) => !isTerminalRun(r.status));
  useInterval(runs.reload, active ? 4000 : null);

  const loadMore = async () => {
    if (!nextCursor) return;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const page = await api.get<RunPage>(`${path}&cursor=${encodeURIComponent(nextCursor)}`);
      setOlder({ path, runs: [...(extra?.runs ?? []), ...page.runs], cursor: page.nextCursor });
    } catch (err) {
      setMoreError(err);
    } finally {
      setLoadingMore(false);
    }
  };

  const go = (next: Filters) => {
    const params = new URLSearchParams();
    if (next.flowId) params.set("flowId", next.flowId);
    if (next.status) params.set("status", next.status);
    if (next.period) params.set("period", next.period);
    const qs = params.toString();
    router.push(qs ? `/runs/?${qs}` : "/runs/");
  };
  const current: Filters = { flowId, status: statusFilter, period: periodFilter };

  const flowName = flowId ? flows.data?.flows.find((f) => f.id === flowId)?.name : null;
  const example = flows.data?.flows.find((f) => f.name === EXAMPLE_FLOW_NAME) ?? flows.data?.flows[0];

  return (
    <main>
      <div className="page-head">
        <h1>실행</h1>
        <div className="row">
          <label className="inline-field">
            흐름
            <select
              value={flowId ?? ""}
              data-testid="run-filter-flow"
              onChange={(e) => go({ ...current, flowId: e.target.value || null })}
            >
              <option value="">전체</option>
              {flowId && !flows.data?.flows.some((f) => f.id === flowId) && <option value={flowId}>지운 흐름</option>}
              {(flows.data?.flows ?? []).map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
          </label>
          <label className="inline-field">
            상태
            <select
              value={statusFilter ?? ""}
              data-testid="run-filter-status"
              onChange={(e) => go({ ...current, status: isRunStatus(e.target.value) ? e.target.value : null })}
            >
              <option value="">전체</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {RUN_STATUS_LABELS[s]}
                </option>
              ))}
            </select>
          </label>
          <label className="inline-field">
            기간
            <select
              value={periodFilter ?? ""}
              data-testid="run-filter-period"
              onChange={(e) => go({ ...current, period: isPeriod(e.target.value) ? e.target.value : null })}
            >
              <option value="">전체</option>
              {(Object.keys(PERIODS) as PeriodKey[]).map((p) => (
                <option key={p} value={p}>
                  {PERIODS[p]}
                </option>
              ))}
            </select>
          </label>
          <GuardedLink href="/usage/" className="btn">
            사용량
          </GuardedLink>
        </div>
      </div>
      {flowId && (
        <p className="muted">
          흐름 {flowName ? <strong>{flowName}</strong> : "하나"}의 실행만 봅니다. <GuardedLink href="/runs/">전체 보기</GuardedLink>
        </p>
      )}
      <ErrorBox error={runs.error} onRetry={runs.reload} />
      {runs.loading && !runs.data && <p className="muted">불러오는 중…</p>}

      {runs.data && list.length === 0 && (
        <div className="empty" data-testid="runs-empty">
          <h2>{statusFilter || flowId || periodFilter ? "조건에 맞는 실행이 없습니다" : "아직 실행이 없습니다"}</h2>
          {example ? (
            <p>
              <GuardedLink href={`/flows/edit/?id=${encodeURIComponent(example.id)}`}>{example.name}</GuardedLink> 흐름을 열고
              &lsquo;실행&rsquo;을 눌러 레포(owner/name)와 이슈 번호를 넣어 보세요.
            </p>
          ) : (
            <p>
              <GuardedLink href="/flows/">흐름</GuardedLink>을 만든 뒤 실행할 수 있습니다.
            </p>
          )}
        </div>
      )}

      {list.length > 0 && (
        <table className="table" data-testid="run-table">
          <thead>
            <tr>
              <th>상태</th>
              <th>흐름</th>
              <th>입력</th>
              <th>시작</th>
              <th>걸린 시간</th>
              <th className="num">토큰</th>
              <th className="num" title={COST_NOTE}>
                비용(추정)
              </th>
            </tr>
          </thead>
          <tbody>
            {list.map((run) => (
              <tr key={run.id} data-run={run.id}>
                <td>
                  <StatusBadge status={run.status} />
                  {run.cancelRequested && !isTerminalRun(run.status) && <span className="muted small"> 취소 요청됨</span>}
                </td>
                <td>
                  <GuardedLink href={`/runs/detail/?id=${encodeURIComponent(run.id)}`}>{run.flowName}</GuardedLink>
                  <span className="muted small"> v{run.flowVersion}</span>
                </td>
                <td>{inputsText(run.inputs)}</td>
                <td>{formatTime(run.createdAt)}</td>
                <td>
                  {typeof run.durationMs === "number" ? formatMs(run.durationMs) : formatDuration(run.startedAt, run.finishedAt)}
                  {run.waitingMs ? <span className="muted small"> (승인 대기 {formatMs(run.waitingMs)})</span> : null}
                </td>
                <td className="num" data-testid="run-tokens">
                  {run.usage ? formatTokens(totalTokens(run.usage)) : "-"}
                </td>
                <td className="num" data-testid="run-cost">
                  {run.usage ? formatCost(run.usage.costUsd, run.usage.costComplete) : "-"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {list.length > 0 && <p className="muted small">{COST_NOTE}</p>}
      <ErrorBox error={moreError} onRetry={() => void loadMore()} />
      {nextCursor && (
        <p>
          <button type="button" className="btn" disabled={loadingMore} onClick={() => void loadMore()} data-testid="runs-more">
            {loadingMore ? "불러오는 중…" : "더 보기"}
          </button>
        </p>
      )}
    </main>
  );
}

/** 실행 탭의 보기: 모든 실행 / 설계 기록(`ai.design` 단계가 있는 실행). */
export function RunsTabs({ design }: { design: boolean }) {
  return (
    <nav className="run-tabs" aria-label="실행 보기">
      <GuardedLink href="/runs/" className={design ? "run-tab" : "run-tab active"}>
        모든 실행
      </GuardedLink>
      <GuardedLink href="/runs/?view=design" className={design ? "run-tab active" : "run-tab"}>
        설계 기록
      </GuardedLink>
    </nav>
  );
}
