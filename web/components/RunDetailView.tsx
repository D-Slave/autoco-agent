"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ApprovalBox } from "@/components/ApprovalBox";
import { ErrorBox, Notice, StatusBadge, useNodeTypes } from "@/components/common";
import { FlowCanvas } from "@/components/FlowCanvas";
import { useApi } from "@/components/SessionProvider";
import { useRunStream } from "@/components/useRunStream";
import { ApiError, errorText, isRecord } from "@/lib/api";
import { formatDuration, formatTime, safeHttpsUrl, stepErrorHint, stepErrorTitle } from "@/lib/format";
import { portTypeTitle, specOf, type NodeTypeIndex } from "@/lib/graph";
import type { StreamStatus } from "@/lib/runEvents";
import { isTerminalRun, type LogEvent, type PortTypeInfo, type RunDetail, type Step, type StepStatus } from "@/lib/types";

const STREAM_LABELS: Record<StreamStatus, string> = {
  idle: "",
  connecting: "실시간 연결 중…",
  open: "실시간",
  reconnecting: "다시 연결하는 중…",
  ended: "끝남",
};

const LOG_KIND_LABELS: Record<string, string> = {
  text: "모델",
  tool_call: "도구",
  tool_result: "결과",
  denied: "거부",
  system: "시스템",
  worker: "엔진",
  result: "요약",
};

export function RunDetailView({ runId }: { runId: string }) {
  const api = useApi();
  const nodeTypes = useNodeTypes();
  const { state, error, dispatch, refresh } = useRunStream(runId);
  const [selected, setSelected] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);

  const run = state.run;
  const statusByNode = useMemo(() => {
    const map: Record<string, StepStatus> = {};
    for (const step of run?.steps ?? []) map[step.nodeId] = step.status;
    return map;
  }, [run]);

  if (error && !run) {
    const notFound = error instanceof ApiError && error.code === "RUN_NOT_FOUND";
    return (
      <main>
        {notFound ? <Notice tone="warn">실행이 없습니다.</Notice> : <ErrorBox error={error} onRetry={() => void refresh()} />}
        <GuardedLink href="/runs/">실행 목록으로</GuardedLink>
      </main>
    );
  }
  if (!run) return <p className="muted">불러오는 중…</p>;

  const waiting = run.steps.filter((s) => s.status === "WAITING_HUMAN");
  const selectedStep = run.steps.find((s) => s.nodeId === selected) ?? null;
  const terminal = isTerminalRun(run.status);

  const cancel = async () => {
    if (!window.confirm("이 실행을 취소할까요? 돌고 있는 단계의 프로세스를 끝냅니다.")) return;
    setCancelling(true);
    setActionError(null);
    try {
      const detail = await api.post<RunDetail>(`/api/runs/${encodeURIComponent(run.id)}/cancel`);
      dispatch({ type: "loaded", run: detail });
    } catch (err) {
      setActionError(errorText(err));
      if (err instanceof ApiError && err.code === "RUN_FINISHED") void refresh();
    } finally {
      setCancelling(false);
    }
  };

  const onStale = () => {
    setActionError("이 단계는 이미 결정됐습니다. 새로 고칩니다.");
    void refresh();
  };

  return (
    <main className="run-detail">
      <div className="page-head">
        <div>
          <h1>
            {run.flowName} <span className="muted small">v{run.flowVersion}</span>
          </h1>
          <p className="muted small">
            실행 <code>{run.id.slice(0, 8)}</code> · 만든 시각 {formatTime(run.createdAt)} · 걸린 시간{" "}
            {formatDuration(run.startedAt, run.finishedAt)}
          </p>
        </div>
        <div className="row">
          <StatusBadge status={run.status} />
          <span className={`stream stream-${state.stream}`} data-testid="stream-status">
            {STREAM_LABELS[state.stream]}
          </span>
          {!terminal && (
            <button type="button" className="btn btn-danger" disabled={cancelling || run.cancelRequested} onClick={() => void cancel()}>
              {run.cancelRequested ? "취소 요청됨" : cancelling ? "취소하는 중…" : "취소"}
            </button>
          )}
        </div>
      </div>

      <dl className="kv small">
        {Object.entries(run.inputs).map(([key, value]) => (
          <div key={key}>
            <dt>{key}</dt>
            <dd>{typeof value === "string" || typeof value === "number" ? String(value) : JSON.stringify(value)}</dd>
          </div>
        ))}
        <div>
          <dt>흐름</dt>
          <dd>
            <GuardedLink href={`/flows/edit/?id=${encodeURIComponent(run.flowId)}`}>편집 화면</GuardedLink>
            <span className="muted"> (실행은 시작 때의 사본으로 돈다)</span>
          </dd>
        </div>
      </dl>
      {run.workDirRemoved && <p className="muted small">보관 기간이 지나 작업 폴더를 지웠습니다.</p>}
      {actionError && <Notice tone="warn">{actionError}</Notice>}

      {waiting.map((step) => (
        <ApprovalBox
          key={step.id}
          runId={run.id}
          step={step}
          onDecided={(updated) => dispatch({ type: "step-updated", step: updated })}
          onStale={onStale}
        />
      ))}

      <div className="run-grid">
        {nodeTypes.data ? (
          <FlowCanvas
            graph={run.graph}
            index={nodeTypes.data.index}
            portTypes={nodeTypes.data.response.portTypes}
            editable={false}
            selectedNodeId={selected}
            onSelectNode={setSelected}
            statusByNode={statusByNode}
            height="24rem"
          />
        ) : (
          <ErrorBox error={nodeTypes.error} onRetry={nodeTypes.reload} />
        )}
        <aside className="side-panel">
          {selectedStep && nodeTypes.data ? (
            <StepDetail step={selectedStep} index={nodeTypes.data.index} portTypes={nodeTypes.data.response.portTypes} />
          ) : (
            <StepTable steps={run.steps} onSelect={setSelected} />
          )}
        </aside>
      </div>

      <LogPanel logs={state.logs} dropped={state.droppedLogs} selectedNode={selected} onClearFilter={() => setSelected(null)} />
    </main>
  );
}

function StepTable({ steps, onSelect }: { steps: Step[]; onSelect: (nodeId: string) => void }) {
  return (
    <section>
      <h3>단계</h3>
      <ul className="step-list">
        {steps.map((step) => (
          <li key={step.id}>
            <button type="button" className="link-button" onClick={() => onSelect(step.nodeId)}>
              {step.nodeId}
            </button>{" "}
            <StatusBadge status={step.status} />
            {step.errorMessage && <div className="field-error small">{step.errorMessage}</div>}
          </li>
        ))}
      </ul>
      <p className="muted small">단계를 누르면 결과와 로그만 봅니다.</p>
    </section>
  );
}

function StepDetail({ step, index, portTypes }: { step: Step; index: NodeTypeIndex; portTypes: PortTypeInfo[] }) {
  const spec = specOf(index, { type: step.nodeType, typeVersion: step.typeVersion });
  return (
    <section data-testid="step-detail" data-step={step.id}>
      <h3>
        {spec?.title ?? step.nodeType} <span className="muted small">{step.nodeId}</span>
      </h3>
      <p>
        <StatusBadge status={step.status} /> <span className="muted small">시도 {step.attempt}</span>
      </p>
      <dl className="kv small">
        <div>
          <dt>시작</dt>
          <dd>{formatTime(step.startedAt)}</dd>
        </div>
        <div>
          <dt>걸린 시간</dt>
          <dd>{formatDuration(step.startedAt, step.finishedAt)}</dd>
        </div>
        {step.decision && (
          <div>
            <dt>결정</dt>
            <dd>{step.decision === "approved" ? "승인" : step.decision === "rejected" ? "반려" : step.decision}</dd>
          </div>
        )}
        {step.decisionNote && (
          <div>
            <dt>메모</dt>
            <dd className="pre">{step.decisionNote}</dd>
          </div>
        )}
      </dl>
      {(step.errorCode || step.errorMessage) && <StepError code={step.errorCode} message={step.errorMessage} />}
      {step.usage && <UsageView usage={step.usage} />}
      {step.outputs &&
        Object.entries(step.outputs).map(([name, value]) => {
          const port = spec?.outputs.find((p) => p.name === name);
          return (
            <div key={name} className="output">
              <h4>
                {port?.title ?? name} {port && <span className="muted small">{portTypeTitle(portTypes, port.type)}</span>}
              </h4>
              <OutputValue type={port?.type ?? ""} value={value} />
            </div>
          );
        })}
    </section>
  );
}

export function StepError({ code, message }: { code: string | null; message: string | null }) {
  const title = stepErrorTitle(code);
  const hint = stepErrorHint(code);
  return (
    <div className="alert alert-bad" data-testid="step-error">
      {title && <strong>{title}</strong>} {code && <code>{code}</code>} {message}
      {hint && <p className="small step-error-hint">{hint}</p>}
    </div>
  );
}

function UsageView({ usage }: { usage: NonNullable<Step["usage"]> }) {
  const parts: string[] = [];
  if (typeof usage.inputTokens === "number") parts.push(`입력 ${usage.inputTokens.toLocaleString()}`);
  if (typeof usage.outputTokens === "number") parts.push(`출력 ${usage.outputTokens.toLocaleString()}`);
  if (typeof usage.cacheReadInputTokens === "number" && usage.cacheReadInputTokens > 0) {
    parts.push(`캐시 읽기 ${usage.cacheReadInputTokens.toLocaleString()}`);
  }
  if (typeof usage.costUsd === "number") parts.push(`$${usage.costUsd.toFixed(4)}`);
  if (typeof usage.numTurns === "number") parts.push(`${usage.numTurns}턴`);
  if (typeof usage.durationMs === "number") parts.push(`${Math.round(usage.durationMs / 1000)}초`);
  if (parts.length === 0) return null;
  return <p className="muted small">사용량: {parts.join(" · ")}</p>;
}

function str(value: unknown): string {
  return typeof value === "string" ? value : typeof value === "number" ? String(value) : "";
}

function ExternalLink({ url, label }: { url: unknown; label: string }) {
  const safe = safeHttpsUrl(url);
  if (!safe) return <span>{label || str(url)}</span>;
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer">
      {label || safe}
    </a>
  );
}

/** 출력 값. 이슈·설계 글은 신뢰하지 않는 글이라 텍스트로만(마크다운도 원문 그대로) 보인다. */
function OutputValue({ type, value }: { type: string; value: unknown }) {
  if (!isRecord(value)) return <pre className="pre-block">{JSON.stringify(value, null, 2)}</pre>;
  switch (type) {
    case "issue":
      return (
        <div>
          <p>
            <ExternalLink url={value.url} label={`${str(value.repo)}#${str(value.number)}`} /> {str(value.title)}
          </p>
          {str(value.body) && <pre className="pre-block">{str(value.body)}</pre>}
        </div>
      );
    case "repo":
      return (
        <p className="small">
          {str(value.repo)} · {str(value.defaultBranch)} · <code>{str(value.commit).slice(0, 12)}</code>
        </p>
      );
    case "spec": {
      const tasks = Array.isArray(value.tasks) ? value.tasks.filter(isRecord) : [];
      return (
        <div>
          <p>
            <strong>{str(value.title)}</strong> {str(value.runner) && <span className="muted small">({str(value.runner)})</span>}
          </p>
          {tasks.length > 0 && (
            <ol className="tasks">
              {tasks.map((task, i) => (
                <li key={i}>
                  <strong>{str(task.key)}</strong> {str(task.title)}
                  {str(task.description) && <p className="small pre">{str(task.description)}</p>}
                  {Array.isArray(task.acceptanceCriteria) && task.acceptanceCriteria.length > 0 && (
                    <ul className="small">
                      {task.acceptanceCriteria.map((c, j) => (
                        <li key={j}>{str(c)}</li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ol>
          )}
          <details>
            <summary>설계 문서(원문)</summary>
            <pre className="pre-block">{str(value.markdown)}</pre>
          </details>
        </div>
      );
    }
    case "approval":
      return (
        <p>
          {value.approved === true ? "승인" : "반려"}
          {str(value.note) && <span className="pre"> · {str(value.note)}</span>}
        </p>
      );
    case "pr":
      return (
        <p>
          <ExternalLink url={value.url} label={`PR #${str(value.number)}`} /> <code>{str(value.branch)}</code>
        </p>
      );
    default:
      return <pre className="pre-block">{JSON.stringify(value, null, 2)}</pre>;
  }
}

function LogPanel({
  logs,
  dropped,
  selectedNode,
  onClearFilter,
}: {
  logs: LogEvent[];
  dropped: number;
  selectedNode: string | null;
  onClearFilter: () => void;
}) {
  const boxRef = useRef<HTMLDivElement>(null);
  const stickRef = useRef(true);
  const shown = selectedNode ? logs.filter((l) => l.nodeId === selectedNode) : logs;

  useEffect(() => {
    const box = boxRef.current;
    if (box && stickRef.current) box.scrollTop = box.scrollHeight;
  }, [shown.length]);

  return (
    <section className="logs" aria-label="로그">
      <div className="row">
        <h3>로그</h3>
        {selectedNode && (
          <span className="small">
            <code>{selectedNode}</code>만 보는 중{" "}
            <button type="button" className="link-button" onClick={onClearFilter}>
              전체 보기
            </button>
          </span>
        )}
        <span className="muted small">{shown.length}줄</span>
      </div>
      {dropped > 0 && <p className="muted small">오래된 로그 {dropped}줄은 화면에서 뺐습니다.</p>}
      <div
        ref={boxRef}
        className="log-box"
        data-testid="log-box"
        onScroll={(e) => {
          const el = e.currentTarget;
          stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
        }}
      >
        {shown.length === 0 ? (
          <p className="muted">아직 로그가 없습니다.</p>
        ) : (
          shown.map((log) => (
            <div key={log.id} className={`log-line log-${log.kind.replace(/[^a-z_]/g, "")}${log.isError ? " log-error" : ""}`}>
              <span className="log-time">{log.at ? new Date(log.at).toLocaleTimeString("ko-KR", { hour12: false }) : ""}</span>
              {log.nodeId && <span className="log-node">{log.nodeId}</span>}
              <span className="log-kind">{LOG_KIND_LABELS[log.kind] ?? log.kind}</span>
              {log.tool && <span className="log-tool">{log.tool}</span>}
              <span className="log-text">{log.text}</span>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
