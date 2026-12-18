"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ApprovalBox } from "@/components/ApprovalBox";
import { useLimits } from "@/components/BudgetViews";
import { ErrorBox, Notice, StatusBadge, useNodeTypes } from "@/components/common";
import { CANVAS_HEIGHT, FlowCanvas } from "@/components/FlowCanvas";
import { useRepos } from "@/components/RepoInput";
import { issueHref } from "@/components/RepoLayout";
import { CheckResults, OutputValue, type StepRef } from "@/components/RunValues";
import { useApi } from "@/components/SessionProvider";
import { StageBoard, useInferredStages } from "@/components/StageBoard";
import { useRunStream } from "@/components/useRunStream";
import { ApiError, errorText } from "@/lib/api";
import { formatAmount, limitTokens } from "@/lib/budget";
import { COST_NOTE, formatCost, formatDuration, formatMs, formatTime, formatTokens, stepErrorHint, stepErrorTitle, sumUsage, totalTokens } from "@/lib/format";
import { portTypeTitle, specOf, type NodeTypeIndex } from "@/lib/graph";
import { maxIteration, type RunViewAction, type StreamStatus } from "@/lib/runEvents";
import { BLOCKS, blockRunStates, nodesOfBlock, type BlockId } from "@/lib/stages";
import {
  isTerminalRun,
  type Graph,
  type LogEvent,
  type PortTypeInfo,
  type Repo,
  type RunDetail,
  type RunTrigger,
  type Step,
  type StepStatus,
} from "@/lib/types";

const WAIT_CI = "github.wait_ci";
const PR_FEEDBACK = "github.pr_feedback";
const CHECK_RUN = "check.run";

/** 사람 승인 단계가 무엇을 승인하는지: 그 단계 입력에 이어진 앞 단계 출력(설계·변경·PR). */
export function approvalSubjects(
  run: Pick<RunDetail, "graph" | "steps">,
  step: Step,
): { port: string; fromPort: string; source: Step; value: unknown }[] {
  return run.graph.edges
    .filter((e) => e.to.node === step.nodeId && !e.loop)
    .flatMap((e) => {
      const source = run.steps.find((s) => s.nodeId === e.from.node);
      const value = source?.outputs?.[e.from.port];
      return source && value !== undefined && value !== null ? [{ port: e.to.port, fromPort: e.from.port, source, value }] : [];
    });
}

/** 반려 출력(`rejected`)이 이어져 있으면 반려해도 실행이 끝나지 않고 되돌아간다. */
export function rejectLoopsBack(graph: Graph, nodeId: string): boolean {
  return graph.edges.some((e) => e.from.node === nodeId && e.from.port === "rejected");
}

function triggerText(trigger: RunDetail["trigger"]): string | null {
  if (!trigger || trigger.kind !== "label") return null;
  const label = trigger as Extract<RunTrigger, { kind: "label" }>;
  return `라벨 ${label.label} (${label.actor}님이 붙임)`;
}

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

/** 실행 레포·이슈가 등록한 레포면 이슈 화면 주소. */
export function issuePageOf(inputs: Record<string, unknown>, repos: Repo[]): { href: string; label: string } | null {
  const repo = typeof inputs.repo === "string" ? inputs.repo : null;
  const issue = typeof inputs.issue === "number" && Number.isInteger(inputs.issue) ? inputs.issue : null;
  if (!repo || !issue) return null;
  const found = repos.find((r) => r.repo.toLowerCase() === repo.toLowerCase());
  return found ? { href: issueHref(found.id, issue), label: `${found.repo} #${issue}` } : null;
}

/** 실행 상세 화면. */
export function RunDetailView({ runId }: { runId: string }) {
  const repos = useRepos(true);
  const nodeTypes = useNodeTypes();
  const { state, error, dispatch, refresh } = useRunStream(runId);
  const [selected, setSelected] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const run = state.run;
  const statusByNode = useStatusByNode(run);
  const iterationByNode = useIterationByNode(run);
  useIterationRefresh(run, refresh);
  // 실행 그래프가 단계 블록으로 읽히면 블록으로(설계 5장), 아니면 노드 그래프로
  const inferred = useInferredStages(run?.graph ?? null);
  const [view, setView] = useState<"simple" | "detail">("simple");
  const [selectedBlock, setSelectedBlock] = useState<BlockId | null>(null);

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

  const selectedStep = run.steps.find((s) => s.nodeId === selected) ?? null;
  const simple = view === "simple" && Boolean(inferred);
  const roles = inferred?.roles ?? {};
  const blockNodes = selectedBlock ? nodesOfBlock(run.graph.nodes.map((n) => n.id), roles, selectedBlock).filter((id) => statusByNode[id] !== undefined) : [];
  const issuePage = issuePageOf(run.inputs, repos.data?.repos ?? []);
  return (
    <main className="run-detail" data-testid="run-detail" data-run={run.id}>
      {issuePage && (
        <p className="small" data-testid="run-issue-link">
          <GuardedLink href={issuePage.href}>← {issuePage.label} 이슈 화면</GuardedLink>
        </p>
      )}
      <div className="page-head">
        <div>
          <h1>
            {run.flowName} <span className="muted small">v{run.flowVersion}</span>
          </h1>
          <RunFacts run={run} />
        </div>
        <div className="row">
          {inferred && (
            <div className="segmented" role="group" aria-label="보기">
              <button type="button" className={`btn btn-small${simple ? " active" : ""}`} aria-pressed={simple} data-testid="view-simple" onClick={() => setView("simple")}>
                간단히
              </button>
              <button
                type="button"
                className={`btn btn-small${simple ? "" : " active"}`}
                aria-pressed={!simple}
                data-testid="view-detail"
                onClick={() => {
                  setView("detail");
                  setSelectedBlock(null);
                }}
              >
                자세히
              </button>
            </div>
          )}
          <RunStatusControls run={run} stream={state.stream} dispatch={dispatch} refresh={refresh} onError={setActionError} />
        </div>
      </div>

      <div className="run-grid">
        {inferred === undefined ? (
          <p className="muted">불러오는 중…</p>
        ) : simple && inferred?.stages && nodeTypes.data ? (
          <StageBoard
            stages={inferred.stages}
            index={nodeTypes.data.index}
            selected={selectedBlock}
            onSelect={(block) => {
              setSelectedBlock(block);
              setSelected(null);
            }}
            issues={new Map()}
            runState={blockRunStates(statusByNode, iterationByNode, roles)}
          />
        ) : nodeTypes.data ? (
          <FlowCanvas
            graph={run.graph}
            index={nodeTypes.data.index}
            portTypes={nodeTypes.data.response.portTypes}
            editable={false}
            selectedNodeId={selected}
            onSelectNode={setSelected}
            statusByNode={statusByNode}
            iterationByNode={iterationByNode}
            loops={run.loops}
            height={CANVAS_HEIGHT}
          />
        ) : (
          <ErrorBox error={nodeTypes.error} onRetry={nodeTypes.reload} />
        )}
        <aside className="side-panel">
          {simple && selectedBlock ? (
            <section data-testid="run-block-result">
              <h2>{BLOCKS.find((b) => b.id === selectedBlock)?.title}</h2>
              {blockNodes.length === 0 && <p className="muted small">이 블록은 아직 돌지 않았습니다.</p>}
              {blockNodes.map((id) => (
                <details key={id} className="block-step" open={blockNodes.length === 1 || statusByNode[id] === "FAILED" || statusByNode[id] === "WAITING_HUMAN"}>
                  <summary>
                    {nodeTitle(run.graph, nodeTypes.data?.index, id)} <StatusBadge status={statusByNode[id]} />
                  </summary>
                  <NodeRunResult run={run} nodeId={id} />
                </details>
              ))}
            </section>
          ) : selectedStep && nodeTypes.data ? (
            <NodeRunResult run={run} nodeId={selectedStep.nodeId} />
          ) : (
            <StepTable steps={run.steps} onSelect={setSelected} />
          )}
        </aside>
      </div>

      {actionError && <Notice tone="warn">{actionError}</Notice>}
      <RunApprovals run={run} dispatch={dispatch} refresh={refresh} onError={setActionError} />
      <RunInputs run={run} />
      {run.workDirRemoved && <p className="muted small">보관 기간이 지나 작업 폴더를 지웠습니다.</p>}

      <LogPanel logs={state.logs} dropped={state.droppedLogs} selectedNode={selected} onClearFilter={() => setSelected(null)} />
    </main>
  );
}

function nodeTitle(graph: Graph, index: NodeTypeIndex | undefined, nodeId: string): string {
  const node = graph.nodes.find((n) => n.id === nodeId);
  return (node && index && specOf(index, node)?.title) || nodeId;
}

/** 노드별 단계 상태(캔버스 색). */
export function useStatusByNode(run: RunDetail | null): Record<string, StepStatus> {
  return useMemo(() => {
    const map: Record<string, StepStatus> = {};
    for (const step of run?.steps ?? []) map[step.nodeId] = step.status;
    return map;
  }, [run]);
}

/** 노드별 현재 회차. */
export function useIterationByNode(run: RunDetail | null): Record<string, number> {
  return useMemo(() => {
    const map: Record<string, number> = {};
    for (const step of run?.steps ?? []) map[step.nodeId] = step.iteration ?? 0;
    return map;
  }, [run]);
}

/** 되돌림이 일어나면(새 회차) 쓴 횟수·지난 회차를 서버에서 다시 읽는다(SSE 단계 이벤트에는 없다). */
export function useIterationRefresh(run: RunDetail | null, refresh: () => Promise<void>) {
  const iterationNow = maxIteration(run);
  useEffect(() => {
    if (iterationNow > 0) void refresh();
  }, [iterationNow, refresh]);
}

/** 실행·단계 상태가 바뀔 때마다 부른다(이슈 화면이 목록을 새로 읽는다). */
export function useRunChanged(run: RunDetail | null, onChange: (() => void) | undefined) {
  const signature = run ? `${run.status}|${run.steps.map((s) => `${s.nodeId}:${s.status}`).join(",")}` : "";
  const onChangeRef = useRef(onChange);
  useEffect(() => {
    onChangeRef.current = onChange;
  });
  useEffect(() => {
    if (signature) onChangeRef.current?.();
  }, [signature]);
}

/** 실행 id·시각·걸린 시간과 토큰·비용 합계. */
export function RunFacts({ run }: { run: RunDetail }) {
  const limits = useLimits();
  const totals = sumUsage([...run.steps, ...(run.history ?? [])].map((s) => s.usage));
  const runLimit = limits.data?.limits.run ?? null;
  return (
    <>
      <p className="muted small">
        실행 <code>{run.id.slice(0, 8)}</code> · 만든 시각 {formatTime(run.createdAt)} · 걸린 시간 {formatDuration(run.startedAt, run.finishedAt)}
        {run.waitingMs ? ` (승인 대기 ${formatMs(run.waitingMs)})` : ""}
      </p>
      {totals && (
        <p className="muted small" data-testid="run-totals" title={COST_NOTE}>
          합계: 토큰 {formatTokens(totalTokens(totals))}(입력 {totals.inputTokens.toLocaleString()} · 출력 {totals.outputTokens.toLocaleString()}
          {totals.cacheReadInputTokens > 0 ? ` · 캐시 읽기 ${totals.cacheReadInputTokens.toLocaleString()}` : ""}) · 비용(추정){" "}
          {formatCost(totals.costUsd, totals.costComplete)} · 모델 단계 {totals.modelSteps}
          {totals.partialSteps ? (
            <span data-testid="partial-steps" title="모델 결과가 끝까지 오지 않은 단계는 흐름 중에 센 토큰만 있고 비용은 모를 수 있습니다">
              {" "}
              (도중까지 센 단계 {totals.partialSteps})
            </span>
          ) : null}
          {runLimit && (runLimit.tokens !== null || runLimit.costUsd !== null) ? (
            <span data-testid="run-limit" title="실행 한 번 한도. 토큰은 입력+출력+캐시 쓰기로 셉니다(캐시 읽기 뺌)">
              {" "}
              · 실행 한도{" "}
              {[
                runLimit.tokens !== null ? `토큰 ${formatAmount("tokens", limitTokens(totals))} / ${formatAmount("tokens", runLimit.tokens)}` : null,
                runLimit.costUsd !== null ? `비용 ${formatAmount("costUsd", totals.costUsd ?? 0)} / ${formatAmount("costUsd", runLimit.costUsd)}` : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          ) : null}
        </p>
      )}
    </>
  );
}

/** 상태 뱃지·실시간 표시·취소 단추. */
export function RunStatusControls({
  run,
  stream,
  dispatch,
  refresh,
  onError,
}: {
  run: RunDetail;
  stream: StreamStatus;
  dispatch: (action: RunViewAction) => void;
  refresh: () => Promise<void>;
  onError: (message: string | null) => void;
}) {
  const api = useApi();
  const [cancelling, setCancelling] = useState(false);
  const cancel = async () => {
    if (!window.confirm("이 실행을 취소할까요? 돌고 있는 단계의 프로세스를 끝냅니다.")) return;
    setCancelling(true);
    onError(null);
    try {
      await api.post<RunDetail>(`/api/runs/${encodeURIComponent(run.id)}/cancel`);
      dispatch({ type: "cancel-requested", runId: run.id });
    } catch (err) {
      onError(errorText(err));
      if (err instanceof ApiError && err.code === "RUN_FINISHED") void refresh();
    } finally {
      setCancelling(false);
    }
  };
  return (
    <>
      <StatusBadge status={run.status} />
      <span className={`stream stream-${stream}`} data-testid="stream-status">
        {STREAM_LABELS[stream]}
      </span>
      {!isTerminalRun(run.status) && (
        <button type="button" className="btn btn-danger" disabled={cancelling || run.cancelRequested} onClick={() => void cancel()}>
          {run.cancelRequested ? "취소 요청됨" : cancelling ? "취소하는 중…" : "취소"}
        </button>
      )}
    </>
  );
}

/** 사람 승인을 기다리는 단계마다 승인 상자(무엇을 승인하는지 앞 단계 출력과 함께). */
export function RunApprovals({
  run,
  dispatch,
  refresh,
  onError,
}: {
  run: RunDetail;
  dispatch: (action: RunViewAction) => void;
  refresh: () => Promise<void>;
  onError: (message: string | null) => void;
}) {
  const nodeTypes = useNodeTypes();
  const index = nodeTypes.data?.index;
  const onStale = () => {
    onError("이 단계는 이미 결정됐습니다. 새로 고칩니다.");
    void refresh();
  };
  return (
    <>
      {run.steps
        .filter((s) => s.status === "WAITING_HUMAN")
        .map((step) => (
          <ApprovalBox
            key={step.id}
            runId={run.id}
            step={step}
            rejectLoops={rejectLoopsBack(run.graph, step.nodeId)}
            onDecided={(updated) => dispatch({ type: "step-updated", step: updated })}
            onStale={onStale}
          >
            {approvalSubjects(run, step).map(({ port, fromPort, source, value }) => {
              const spec = index ? specOf(index, { type: source.nodeType, typeVersion: source.typeVersion }) : undefined;
              const outPort = spec?.outputs.find((p) => p.name === fromPort);
              return (
                <div key={port} className="output approval-subject" data-subject={port}>
                  <h4>
                    {outPort?.title ?? port} <span className="muted small">{source.nodeId}</span>
                  </h4>
                  <OutputValue type={outPort?.type ?? port} value={value} step={{ runId: run.id, stepId: source.id, workDirRemoved: run.workDirRemoved }} />
                </div>
              );
            })}
          </ApprovalBox>
        ))}
    </>
  );
}

/** 실행 입력·시작 방식·흐름 편집 링크. */
function RunInputs({ run }: { run: RunDetail }) {
  return (
    <dl className="kv small">
      {Object.entries(run.inputs).map(([key, value]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{typeof value === "string" || typeof value === "number" ? String(value) : JSON.stringify(value)}</dd>
        </div>
      ))}
      {triggerText(run.trigger) && (
        <div>
          <dt>시작</dt>
          <dd>{triggerText(run.trigger)}</dd>
        </div>
      )}
      <div>
        <dt>흐름</dt>
        <dd>
          <GuardedLink href={`/flows/edit/?id=${encodeURIComponent(run.flowId)}`}>편집 화면</GuardedLink>
          <span className="muted"> (실행은 시작 때의 사본으로 돈다)</span>
        </dd>
      </div>
    </dl>
  );
}

/** 그 노드의 이번 실행 결과(입력·결과·로그·지난 회차). 이 실행에 없는 노드면 안내. */
export function NodeRunResult({ run, nodeId }: { run: RunDetail; nodeId: string }) {
  const nodeTypes = useNodeTypes();
  const step = run.steps.find((s) => s.nodeId === nodeId);
  if (!step) return <p className="muted small" data-testid="step-missing">이 실행에는 이 노드가 없습니다(실행 뒤에 더한 노드).</p>;
  if (!nodeTypes.data) return null;
  return (
    <StepDetail
      step={step}
      history={(run.history ?? []).filter((s) => s.nodeId === nodeId)}
      stepRef={{ runId: run.id, stepId: step.id, workDirRemoved: run.workDirRemoved }}
      index={nodeTypes.data.index}
      portTypes={nodeTypes.data.response.portTypes}
    />
  );
}

export function StepTable({ steps, onSelect, below = false }: { steps: Step[]; onSelect: (nodeId: string) => void; below?: boolean }) {
  return (
    <section className={below ? "step-table-below" : undefined} data-testid={below ? "step-table" : undefined}>
      <h3>단계</h3>
      <ul className="step-list">
        {steps.map((step) => (
          <li key={step.id}>
            <button type="button" className="link-button" onClick={() => onSelect(step.nodeId)}>
              {step.nodeId}
            </button>{" "}
            <StatusBadge status={step.status} />
            {step.startedAt && <span className="muted small"> {formatDuration(step.startedAt, step.finishedAt)}</span>}
            {(step.iteration ?? 0) > 0 && <span className="iteration-tag">회차 {(step.iteration ?? 0) + 1}</span>}
            {step.skippedBranch && <span className="muted small"> 갈래가 아니라 건너뜀</span>}
            {step.nodeType === WAIT_CI && step.status === "RUNNING" && <span className="muted small"> CI 기다리는 중…</span>}
            {step.nodeType === PR_FEEDBACK && step.status === "RUNNING" && <span className="muted small"> PR 리뷰 기다리는 중…</span>}
            {step.errorMessage && <div className="field-error small">{step.errorMessage}</div>}
          </li>
        ))}
      </ul>
      <p className="muted small">단계를 누르면 결과와 로그만 봅니다.</p>
    </section>
  );
}

function StepDetail({
  step,
  history,
  stepRef,
  index,
  portTypes,
}: {
  step: Step;
  history: Step[];
  stepRef: StepRef;
  index: NodeTypeIndex;
  portTypes: PortTypeInfo[];
}) {
  return (
    <section data-testid="step-detail" data-step={step.id}>
      <StepBody step={step} stepRef={stepRef} index={index} portTypes={portTypes} />
      {history.length > 0 && (
        <section className="history" data-testid="step-history">
          <h4>지난 회차 {history.length}개</h4>
          {[...history].sort((a, b) => (b.iteration ?? 0) - (a.iteration ?? 0)).map((past) => (
            <details key={past.id} data-iteration={past.iteration ?? 0}>
              <summary>
                회차 {(past.iteration ?? 0) + 1} <StatusBadge status={past.status} />
              </summary>
              <StepBody step={past} stepRef={{ ...stepRef, stepId: past.id }} index={index} portTypes={portTypes} nested />
            </details>
          ))}
        </section>
      )}
    </section>
  );
}

function StepBody({
  step,
  stepRef,
  index,
  portTypes,
  nested = false,
}: {
  step: Step;
  stepRef: StepRef;
  index: NodeTypeIndex;
  portTypes: PortTypeInfo[];
  nested?: boolean;
}) {
  const spec = specOf(index, { type: step.nodeType, typeVersion: step.typeVersion });
  const finished = step.status === "SUCCEEDED" || step.status === "FAILED";
  return (
    <div className={nested ? "step-body nested" : "step-body"}>
      {!nested && (
        <h3>
          {spec?.title ?? step.nodeType} <span className="muted small">{step.nodeId}</span>
        </h3>
      )}
      <p>
        <StatusBadge status={step.status} /> <span className="muted small">시도 {step.attempt}</span>
        {(step.iteration ?? 0) > 0 && <span className="iteration-tag">회차 {(step.iteration ?? 0) + 1}</span>}
      </p>
      {step.skippedBranch && <p className="muted small">앞 노드가 이 갈래를 고르지 않아 건너뛰었습니다.</p>}
      {step.nodeType === WAIT_CI && step.status === "RUNNING" && (
        <p className="small" data-testid="ci-waiting">
          GitHub 검사가 모두 끝나기를 기다리는 중입니다. 서버를 다시 켜도 이어서 기다립니다.
        </p>
      )}
      {step.nodeType === PR_FEEDBACK && step.status === "RUNNING" && (
        <p className="small" data-testid="review-waiting">
          {step.waitMessage ?? "PR 리뷰를 기다리는 중입니다."} 쓰기 권한자의 승인이면 다음으로, 지적이면 구현으로 되돌아갑니다.
        </p>
      )}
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
      {step.nodeType === CHECK_RUN && finished && step.outputs && (
        <div className="output">
          <h4>검사 결과</h4>
          <CheckResults runId={stepRef.runId} stepId={step.id} />
        </div>
      )}
      {step.outputs &&
        Object.entries(step.outputs).map(([name, value]) => {
          const port = spec?.outputs.find((p) => p.name === name);
          return (
            <div key={name} className="output">
              <h4>
                {port?.title ?? name} {port && <span className="muted small">{portTypeTitle(portTypes, port.type)}</span>}
                {port?.branch && <span className="port-tag">갈래</span>}
              </h4>
              <OutputValue type={port?.type ?? ""} value={value} step={stepRef} />
            </div>
          );
        })}
    </div>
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

export function LogPanel({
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
