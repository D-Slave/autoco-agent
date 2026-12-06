"use client";

import { useRouter } from "next/navigation";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox, StatusBadge } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { formatDuration, formatTime, RUN_STATUS_LABELS } from "@/lib/format";
import { EXAMPLE_FLOW_NAME } from "@/lib/graph";
import { useInterval, useLoad } from "@/lib/hooks";
import { isTerminalRun, type FlowSummary, type RunStatus, type RunSummary } from "@/lib/types";

const STATUSES = Object.keys(RUN_STATUS_LABELS) as RunStatus[];

function isRunStatus(value: string | null): value is RunStatus {
  return value !== null && (STATUSES as string[]).includes(value);
}

function inputsText(inputs: Record<string, unknown>): string {
  const repo = typeof inputs.repo === "string" ? inputs.repo : "";
  const issue = typeof inputs.issue === "number" ? `#${inputs.issue}` : "";
  return [repo, issue].filter(Boolean).join(" ") || "-";
}

export function RunList({ flowId, status }: { flowId: string | null; status: string | null }) {
  const api = useApi();
  const router = useRouter();
  const statusFilter = isRunStatus(status) ? status : null;
  const query = new URLSearchParams({ limit: "50" });
  if (flowId) query.set("flowId", flowId);
  if (statusFilter) query.set("status", statusFilter);
  const path = `/api/runs?${query.toString()}`;
  const runs = useLoad(path, () => api.get<{ runs: RunSummary[] }>(path));
  const flows = useLoad("flows", () => api.get<{ flows: FlowSummary[] }>("/api/flows"));

  const list = runs.data?.runs ?? [];
  const active = list.some((r) => !isTerminalRun(r.status));
  useInterval(runs.reload, active ? 4000 : null);

  const setFilter = (next: RunStatus | null) => {
    const params = new URLSearchParams();
    if (flowId) params.set("flowId", flowId);
    if (next) params.set("status", next);
    const qs = params.toString();
    router.push(qs ? `/runs/?${qs}` : "/runs/");
  };

  const flowName = flowId ? flows.data?.flows.find((f) => f.id === flowId)?.name : null;
  const example = flows.data?.flows.find((f) => f.name === EXAMPLE_FLOW_NAME) ?? flows.data?.flows[0];

  return (
    <main>
      <div className="page-head">
        <h1>실행</h1>
        <label className="inline-field">
          상태
          <select value={statusFilter ?? ""} onChange={(e) => setFilter(isRunStatus(e.target.value) ? e.target.value : null)}>
            <option value="">전체</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {RUN_STATUS_LABELS[s]}
              </option>
            ))}
          </select>
        </label>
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
          <h2>{statusFilter || flowId ? "조건에 맞는 실행이 없습니다" : "아직 실행이 없습니다"}</h2>
          {example ? (
            <p>
              <GuardedLink href={`/flows/edit/?id=${encodeURIComponent(example.id)}`}>{example.name}</GuardedLink> 흐름을 열고
              &lsquo;실행&rsquo;을 눌러 레포(owner/name)와 이슈 번호를 넣어 보세요.
            </p>
          ) : (
            <p>
              <GuardedLink href="/">흐름</GuardedLink>을 만든 뒤 실행할 수 있습니다.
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
                <td>{formatDuration(run.startedAt, run.finishedAt)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}
