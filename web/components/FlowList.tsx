"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox, Notice, useNodeTypes } from "@/components/common";
import { RunStartDialog } from "@/components/RunStartDialog";
import { useApi } from "@/components/SessionProvider";
import { errorText } from "@/lib/api";
import { formatTime } from "@/lib/format";
import { EXAMPLE_FLOW_NAME, exampleGraph } from "@/lib/graph";
import { useLoad } from "@/lib/hooks";
import type { Flow, FlowSummary } from "@/lib/types";

export function FlowList() {
  const api = useApi();
  const router = useRouter();
  const nodeTypes = useNodeTypes();
  const flows = useLoad("flows", () => api.get<{ flows: FlowSummary[] }>("/api/flows"));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [runTarget, setRunTarget] = useState<Flow | null>(null);

  const editHref = (id: string) => `/flows/edit/?id=${encodeURIComponent(id)}`;

  const create = async (name: string, graph?: Flow["graph"]) => {
    setBusy(true);
    setError(null);
    try {
      const flow = await api.post<Flow>("/api/flows", graph ? { name, graph } : { name });
      router.push(editHref(flow.id));
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  const remove = async (flow: FlowSummary) => {
    if (!window.confirm("이 흐름을 지울까요? 이미 만든 실행 기록은 남습니다.")) return;
    setError(null);
    try {
      await api.delete(`/api/flows/${encodeURIComponent(flow.id)}`);
      flows.setData((current) => (current ? { flows: current.flows.filter((f) => f.id !== flow.id) } : current));
    } catch (err) {
      setError(errorText(err));
    }
  };

  const openRun = async (summary: FlowSummary) => {
    setError(null);
    try {
      setRunTarget(await api.get<Flow>(`/api/flows/${encodeURIComponent(summary.id)}`));
    } catch (err) {
      setError(errorText(err));
    }
  };

  const list = flows.data?.flows ?? [];
  const example = list.find((f) => f.name === EXAMPLE_FLOW_NAME);

  return (
    <main>
      <div className="page-head">
        <h1>흐름</h1>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void create("새 흐름")}>
          새 흐름
        </button>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      <ErrorBox error={flows.error} onRetry={flows.reload} />
      {flows.loading && !flows.data && <p className="muted">불러오는 중…</p>}

      {flows.data && list.length === 0 && (
        <div className="empty" data-testid="flows-empty">
          <h2>아직 흐름이 없습니다</h2>
          <p>
            처음 실행할 때 예제 흐름 <strong>{EXAMPLE_FLOW_NAME}</strong>을 넣어 둡니다. 지웠다면 다시 만들 수 있습니다.
          </p>
          <div className="row">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void create(EXAMPLE_FLOW_NAME, exampleGraph())}>
              예제 흐름 만들기
            </button>
            <button type="button" className="btn" disabled={busy} onClick={() => void create("새 흐름")}>
              빈 흐름 만들기
            </button>
          </div>
        </div>
      )}

      {example && (
        <div className="hint" data-testid="example-hint">
          처음이라면 예제 흐름 <GuardedLink href={editHref(example.id)}>{example.name}</GuardedLink>을 열어 보세요. 레포와 이슈 번호를 넣고
          실행하면 이슈를 읽어 설계를 만들고, 승인하면 설계 문서 PR을 엽니다.
        </div>
      )}

      {list.length > 0 && (
        <table className="table" data-testid="flow-table">
          <thead>
            <tr>
              <th>이름</th>
              <th>노드</th>
              <th>검증</th>
              <th>버전</th>
              <th>고친 시각</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {list.map((flow) => (
              <tr key={flow.id} data-flow={flow.id}>
                <td>
                  <GuardedLink href={editHref(flow.id)}>{flow.name}</GuardedLink>
                </td>
                <td>{flow.nodeCount}</td>
                <td>{flow.valid ? <span className="badge tone-ok">통과</span> : <span className="badge tone-bad">문제 있음</span>}</td>
                <td>{flow.version}</td>
                <td>{formatTime(flow.updatedAt)}</td>
                <td className="actions">
                  <button
                    type="button"
                    className="btn btn-small"
                    disabled={!flow.valid || !nodeTypes.data}
                    title={flow.valid ? undefined : "검증 문제를 고치고 저장하세요"}
                    onClick={() => void openRun(flow)}
                  >
                    실행
                  </button>
                  <GuardedLink href={`/runs/?flowId=${encodeURIComponent(flow.id)}`} className="btn btn-small">
                    실행 기록
                  </GuardedLink>
                  <button type="button" className="btn btn-small btn-danger" onClick={() => void remove(flow)}>
                    지우기
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {runTarget && nodeTypes.data && (
        <RunStartDialog
          flowId={runTarget.id}
          flowName={runTarget.name}
          graph={runTarget.graph}
          index={nodeTypes.data.index}
          onClose={() => setRunTarget(null)}
          onStarted={(run) => router.push(`/runs/detail/?id=${encodeURIComponent(run.id)}`)}
        />
      )}
    </main>
  );
}
