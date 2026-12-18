"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox, Notice, useNodeTypes } from "@/components/common";
import { RunStartDialog } from "@/components/RunStartDialog";
import { useApi } from "@/components/SessionProvider";
import { SetupBanner } from "@/components/SetupView";
import { ApiError, errorText } from "@/lib/api";
import { formatTime } from "@/lib/format";
import { EXAMPLE_FLOW_NAME, exampleGraph, LABEL_TRIGGER } from "@/lib/graph";
import { useLoad } from "@/lib/hooks";
import { readText } from "@/lib/skills";
import type { Flow, FlowSummary } from "@/lib/types";

/** 가져올 파일 상한(P1 API 2장, 서버와 같다). */
export const IMPORT_MAX_BYTES = 256 * 1024;

export interface ImportResult {
  flow: Flow;
  unmatchedSkills: { nodeId: string; name: string }[];
}

/** 예제 흐름 v2(서버가 처음 실행 때 넣는다). */
export const EXAMPLE_V2_NAME = "이슈 → 설계 → 승인 → 구현 → 리뷰 → 검사 → PR";

export function importErrorText(error: unknown): string {
  if (error instanceof ApiError && error.code === "IMPORT_INVALID" && error.fields.length > 0) {
    return `${error.message}: ${error.fields.join(", ")}`;
  }
  return errorText(error);
}

export function FlowList() {
  const api = useApi();
  const router = useRouter();
  const nodeTypes = useNodeTypes();
  const flows = useLoad("flows", () => api.get<{ flows: FlowSummary[] }>("/api/flows"));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [runTarget, setRunTarget] = useState<Flow | null>(null);
  const [imported, setImported] = useState<ImportResult | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const editHref = (id: string) => `/flows/edit/?id=${encodeURIComponent(id)}`;

  const create = async (name: string, graph?: Flow["graph"]) => {
    setBusy(true);
    setError(null);
    try {
      // 새 흐름은 단계 블록 흐름으로 시작한다(기본 단계 설정, 자세히 보기로 바꿀 수 있다)
      const flow = await api.post<Flow>("/api/flows", graph ? { name, graph } : { name, stages: {} });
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

  const importFile = async (file: File | undefined) => {
    if (fileRef.current) fileRef.current.value = "";
    if (!file) return;
    setError(null);
    setImported(null);
    if (file.size > IMPORT_MAX_BYTES) {
      setError("가져올 파일이 너무 큽니다(256KB까지)");
      return;
    }
    setBusy(true);
    try {
      const result = await api.postText<ImportResult>("/api/flows/import", await readText(file));
      setImported(result);
      flows.reload();
    } catch (err) {
      setError(importErrorText(err));
    } finally {
      setBusy(false);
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
  const exampleV2 = list.find((f) => f.name === EXAMPLE_V2_NAME);

  return (
    <main>
      <SetupBanner />
      <div className="page-head">
        <h1>흐름</h1>
        <div className="row">
          <button type="button" className="btn" disabled={busy} onClick={() => fileRef.current?.click()}>
            가져오기
          </button>
          <input
            ref={fileRef}
            type="file"
            accept=".json,application/json"
            className="sr-only"
            data-testid="import-file"
            aria-label="가져올 흐름 파일"
            onChange={(e) => void importFile(e.target.files?.[0])}
          />
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void create("새 흐름")}>
            새 흐름
          </button>
        </div>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {imported && (
        <div className="alert alert-warn" role="status" data-testid="import-result">
          <span>
            <GuardedLink href={editHref(imported.flow.id)}>{imported.flow.name}</GuardedLink>(으)로 가져왔습니다. 꺼진 채로 만들었으니 실행 전에 열어서 추가 지시·스킬을
            읽어 보세요.
            {!imported.flow.validation.valid && " 검증 문제가 있어 초안으로 저장했습니다."}
          </span>
          {imported.unmatchedSkills.length > 0 && (
            <span>
              {" "}
              내 스킬에서 찾지 못해 뺀 스킬: {imported.unmatchedSkills.map((s) => `${s.name}(${s.nodeId})`).join(", ")}
            </span>
          )}
        </div>
      )}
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
              새 흐름 만들기
            </button>
          </div>
        </div>
      )}

      {example && (
        <div className="hint" data-testid="example-hint">
          처음이라면 예제 흐름 <GuardedLink href={editHref(example.id)}>{example.name}</GuardedLink>을 열어 보세요. 레포와 이슈 번호를 넣고
          실행하면 이슈를 읽어 설계를 만들고, 승인하면 설계 문서 PR을 엽니다.
          {exampleV2 && (
            <>
              {" "}
              코드까지 고치려면 <GuardedLink href={editHref(exampleV2.id)}>{exampleV2.name}</GuardedLink>을 쓰세요(레포에 <code>.autoco-agent.yml</code>이 있어야
              합니다).
            </>
          )}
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
                  {flow.active && <span className="badge tone-ok">켜짐</span>}
                  {flow.imported && <span className="badge tone-warn">가져옴</span>}
                </td>
                <td>{flow.nodeCount}</td>
                <td>{flow.valid ? <span className="badge tone-ok">통과</span> : <span className="badge tone-bad">문제 있음</span>}</td>
                <td>{flow.version}</td>
                <td>{formatTime(flow.updatedAt)}</td>
                <td className="actions">
                  <button
                    type="button"
                    className="btn btn-small"
                    disabled={!flow.valid || !nodeTypes.data || flow.trigger === LABEL_TRIGGER}
                    title={
                      flow.trigger === LABEL_TRIGGER
                        ? "라벨 트리거 흐름은 켜 두면 라벨이 붙을 때 실행됩니다"
                        : flow.valid
                          ? undefined
                          : "검증 문제를 고치고 저장하세요"
                    }
                    onClick={() => void openRun(flow)}
                  >
                    실행
                  </button>
                  <GuardedLink href={`/runs/?flowId=${encodeURIComponent(flow.id)}`} className="btn btn-small">
                    실행 기록
                  </GuardedLink>
                  <button
                    type="button"
                    className="btn btn-small btn-danger"
                    disabled={flow.active === true}
                    title={flow.active ? "켜져 있는 흐름은 지울 수 없습니다. 먼저 끄세요" : undefined}
                    onClick={() => void remove(flow)}
                  >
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
