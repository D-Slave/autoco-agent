"use client";

// 이슈 상세(설계 `docs/specs/2026-12-14-repo-workspace.md` 2장): 맨 위는 이슈 제목 한 줄, 그 아래 캔버스와 오른쪽 노드 추가 메뉴뿐.
// 캔버스는 늘 고칠 수 있고 지난 실행의 상태를 노드 색으로 보인다. 도구줄·승인·고른 노드·이번 실행·실행 기록·이슈 정보는 캔버스 아래에.
// 이슈 글은 신뢰하지 않는 글이라 글자로만 그린다.

import { useRouter } from "next/navigation";
import { Fragment, useEffect, useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { checksHref, missingChecks } from "@/components/ChecksConfigDialog";
import { ErrorBox, Notice, StatusBadge, useNodeTypes } from "@/components/common";
import { IssueFlowEditor } from "@/components/FlowEditor";
import { Markdown } from "@/components/Markdown";
import { NewDesignView } from "@/components/NewDesignView";
import { issueDesignHref, issueHref, rememberRepo, repoHref } from "@/components/RepoLayout";
import { PhaseBadge, phaseOf, runnableFlows } from "@/components/RepoIssuesView";
import {
  LogPanel,
  NodeRunResult,
  RunApprovals,
  RunFacts,
  RunStatusControls,
  StepTable,
  useIterationByNode,
  useIterationRefresh,
  useRunChanged,
  useStatusByNode,
} from "@/components/RunDetailView";
import { ExternalLink } from "@/components/RunValues";
import { useApi } from "@/components/SessionProvider";
import { useRunStream } from "@/components/useRunStream";
import { ApiError } from "@/lib/api";
import { formatTime, toneOf } from "@/lib/format";
import { specOf, type NodeTypeIndex } from "@/lib/graph";
import { useInterval, useLoad } from "@/lib/hooks";
import type { RunViewAction, StreamStatus } from "@/lib/runEvents";
import { isTerminalRun, type FlowSummary, type IssueDetail, type LogEvent, type RunDetail } from "@/lib/types";

const POLL_MS = 15_000;
// 진행 단계 줄에서 빼는 노드(시작·실행기·스킬 고르기는 일의 단계가 아니다)
const HIDDEN_PREFIXES = ["trigger.", "runner.", "skill."];

const STATUS_MARKS: Record<string, string> = {
  SUCCEEDED: "✓",
  RUNNING: "●",
  WAITING_HUMAN: "◆",
  FAILED: "✗",
  REJECTED: "✗",
  CANCELLED: "■",
  SKIPPED: "–",
  PENDING: "·",
  QUEUED: "·",
};

/** 실행의 일 단계(시작·실행기·스킬 노드 뺌)와 상태. */
export function stageLine(
  run: { steps?: { nodeId: string; nodeType: string; typeVersion: number; status: string }[] },
  index: NodeTypeIndex | undefined,
): { nodeId: string; title: string; status: string }[] {
  return (run.steps ?? [])
    .filter((step) => !HIDDEN_PREFIXES.some((prefix) => step.nodeType.startsWith(prefix)))
    .map((step) => ({
      nodeId: step.nodeId,
      title: (index && specOf(index, { type: step.nodeType, typeVersion: step.typeVersion })?.title) || step.nodeId,
      status: step.status,
    }));
}

export function IssueDetailView({
  repoId,
  number,
  runId,
  editFlowId = null,
}: {
  repoId: string;
  number: number;
  runId: string | null;
  /** 처음 캔버스에 열 흐름(이슈 목록의 "고쳐서 실행") */
  editFlowId?: string | null;
}) {
  const api = useApi();
  const router = useRouter();
  const detail = useLoad(`issue:${repoId}:${number}`, () =>
    api.get<IssueDetail>(`/api/repos/${encodeURIComponent(repoId)}/issues/${number}`),
  );
  useEffect(() => rememberRepo(repoId), [repoId]);
  const issue = detail.data?.issue;
  const runs = issue?.runs ?? [];
  const selected = runs.find((run) => run.id === runId) ?? runs[0] ?? null;
  // 고른 실행이 아직 목록에 없으면(막 시작했거나 51번째 이전) 그 실행만 보인다
  const shownRunId = runId ?? selected?.id ?? null;
  const busy = runs.some((run) => ["QUEUED", "RUNNING", "WAITING_HUMAN"].includes(run.status)) || (runId !== null && !runs.some((r) => r.id === runId));
  useInterval(detail.reload, busy ? POLL_MS : null);

  if (detail.error && !detail.data) {
    return (
      <main>
        <ErrorBox error={detail.error} onRetry={detail.reload} />
        <GuardedLink href={repoHref(repoId)}>이슈 목록으로</GuardedLink>
      </main>
    );
  }
  if (!detail.data || !issue) return <p className="muted">불러오는 중…</p>;

  const repo = detail.data.repo;
  const shownRun = runs.find((run) => run.id === shownRunId) ?? null;
  const workspace = {
    repo: repo.repo,
    issue: issue.number,
    lastFlowId: runs[0]?.flowId ?? null,
    editFlowId,
    onStarted: (run: RunDetail) => {
      detail.reload();
      router.push(issueHref(repoId, number, run.id));
    },
  };
  return (
    <main className="issue-detail" data-testid="issue-detail" data-issue={issue.number}>
      <div className="issue-titlebar" data-testid="issue-titlebar">
        <h1 className="issue-heading">
          <span className="muted">#{issue.number}</span> <span className="issue-title">{issue.title}</span>
        </h1>
        <span className="muted small">{repo.repo}</span>
        {issue.state === "closed" ? <span className="badge tone-muted">닫힘</span> : <span className="badge tone-neutral">열림</span>}
        {shownRun && <StatusBadge status={shownRun.status} />}
      </div>

      {shownRunId ? (
        <IssueRunWorkspace key={shownRunId} runId={shownRunId} onChange={detail.reload} {...workspace} />
      ) : (
        <IssueWorkspace run={null} {...workspace} />
      )}

      {missingChecks(repo) && (
        <Notice tone="warn">
          <span data-testid="issue-checks-missing">
            이 레포는 검사 설정이 없어 <strong>검사 실행</strong>이 있는 흐름(구현 흐름)은 검사 단계에서 멈춥니다.{" "}
            <GuardedLink href={checksHref(repo.id)}>검사 설정 정하기</GuardedLink>
          </span>
        </Notice>
      )}

      {runs.length > 0 && (
        <section className="issue-runs" data-testid="issue-runs">
          <h2>이 이슈의 실행 {runs.length}</h2>
          <ul className="step-list">
            {runs.map((run) => (
              <li key={run.id} className={run.id === shownRunId ? "selected" : undefined} data-run={run.id}>
                <StatusBadge status={run.status} />{" "}
                {run.id === shownRunId ? (
                  <strong>{run.flowName}</strong>
                ) : (
                  <GuardedLink href={issueHref(repoId, number, run.id)}>{run.flowName}</GuardedLink>
                )}{" "}
                <span className="muted small">
                  {formatTime(run.createdAt)} · <code>{run.id.slice(0, 8)}</code>
                </span>
                {run.pr && (
                  <span className="small">
                    {" "}
                    · <ExternalLink url={run.pr.url} label={run.pr.number ? `PR #${run.pr.number}` : "PR"} />
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="issue-info" data-testid="issue-info">
        <h2>이슈</h2>
        <p className="small breadcrumb">
          <GuardedLink href={repoHref(repoId)}>← {repo.repo} 이슈 목록</GuardedLink>
        </p>
        <p className="muted small">
          <PhaseBadge phase={phaseOf(issue)} />
          {issue.labels.map((label) => (
            <span key={label} className="label-chip">
              {label}
            </span>
          ))}
          {issue.author && <span>{issue.author}</span>}
          {issue.updatedAt && <span> · {formatTime(issue.updatedAt)} 갱신</span>}
          {issue.url && (
            <span>
              {" "}
              · <ExternalLink url={issue.url} label="GitHub에서 보기" />
            </span>
          )}
        </p>
        <p>
          <GuardedLink href={issueDesignHref(repoId, number)} className="btn" testId="issue-design">
            설계 시작
          </GuardedLink>
        </p>
        <details className="issue-body" data-testid="issue-body">
          <summary>이슈 내용</summary>
          {issue.body.trim() ? <Markdown text={issue.body} /> : <p className="muted small">본문이 없습니다.</p>}
        </details>
      </section>
    </main>
  );
}

/** 이슈에서 여는 설계 시작: 새 설계 양식을 레포·이슈를 고정해 보이고, 시작하면 이슈 화면에서 그 실행을 본다. */
export function IssueDesignView({ repoId, number }: { repoId: string; number: number }) {
  const api = useApi();
  const detail = useLoad(`issue:${repoId}:${number}`, () =>
    api.get<IssueDetail>(`/api/repos/${encodeURIComponent(repoId)}/issues/${number}`),
  );
  useEffect(() => rememberRepo(repoId), [repoId]);
  if (detail.error && !detail.data) {
    return (
      <main>
        <ErrorBox error={detail.error} onRetry={detail.reload} />
        <GuardedLink href={issueHref(repoId, number)}>이슈로 돌아가기</GuardedLink>
      </main>
    );
  }
  if (!detail.data) return <p className="muted">불러오는 중…</p>;
  const { repo, issue } = detail.data;
  return (
    <main data-testid="issue-design-page">
      <p className="small breadcrumb">
        <GuardedLink href={repoHref(repoId)}>{repo.repo}</GuardedLink> <span className="muted">›</span>{" "}
        <GuardedLink href={issueHref(repoId, number)}>#{issue.number}</GuardedLink> <span className="muted">›</span> 설계 시작
      </p>
      <div className="page-head">
        <h1 className="issue-heading">
          설계 시작 <span className="muted">#{issue.number}</span> <span className="issue-title">{issue.title}</span>
        </h1>
      </div>
      <NewDesignView rerunId={null} fixed={{ repoId, repo: repo.repo, issue: issue.number }} />
    </main>
  );
}

interface WorkspaceProps {
  repo: string;
  issue: number;
  /** 가장 최근 실행의 흐름(실행이 없을 때 기본으로 고르지 않는다: 지난번에 쓴 흐름 표시용) */
  lastFlowId: string | null;
  /** 처음 캔버스에 열 흐름(없으면 보는 실행의 흐름, 실행도 없으면 지난번에 쓴 흐름·첫 흐름) */
  editFlowId: string | null;
  onStarted: (run: RunDetail) => void;
}

/** 보는 실행을 실시간으로 받아 캔버스(노드 색)와 아래 칸(승인·이번 실행)에 넘긴다. */
function IssueRunWorkspace({ runId, onChange, ...props }: WorkspaceProps & { runId: string; onChange: () => void }) {
  const { state, error, dispatch, refresh } = useRunStream(runId);
  const run = state.run;
  useIterationRefresh(run, refresh);
  useRunChanged(run, onChange);
  if (error && !run) {
    const notFound = error instanceof ApiError && error.code === "RUN_NOT_FOUND";
    return notFound ? <Notice tone="warn">실행이 없습니다.</Notice> : <ErrorBox error={error} onRetry={() => void refresh()} />;
  }
  if (!run) return <p className="muted">불러오는 중…</p>;
  return <IssueWorkspace run={{ run, stream: state.stream, logs: state.logs, droppedLogs: state.droppedLogs, dispatch, refresh }} {...props} />;
}

interface ShownRun {
  run: RunDetail;
  stream: StreamStatus;
  logs: LogEvent[];
  droppedLogs: number;
  dispatch: (action: RunViewAction) => void;
  refresh: () => Promise<void>;
}

/** 캔버스에 연 것: 흐름 하나. `fromRun`이면 그 흐름 대신 보는 실행의 그래프(그 실행에 고친 것 포함)와 상태 색. */
interface CanvasSource {
  flowId: string;
  fromRun: boolean;
}

/** 이슈 화면의 캔버스와 그 아래 칸. 실행하면 레포·이슈 번호를 채워 바로 시작한다(고친 것은 이번 실행에만). */
function IssueWorkspace({ repo, issue, lastFlowId, editFlowId, onStarted, run: shown }: WorkspaceProps & { run: ShownRun | null }) {
  const api = useApi();
  const flows = useLoad("flows", () => api.get<{ flows: FlowSummary[] }>("/api/flows"));
  const run = shown?.run ?? null;
  const [picked, setPicked] = useState<CanvasSource | null>(
    editFlowId ? { flowId: editFlowId, fromRun: false } : run ? { flowId: run.flowId, fromRun: true } : null,
  );
  const [selected, setSelected] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const statusByNode = useStatusByNode(run);
  const iterationByNode = useIterationByNode(run);
  const runnable = runnableFlows(flows.data?.flows ?? []);
  const fallback = runnable.find((f) => f.id === lastFlowId) ?? runnable[0];
  const source: CanvasSource | null = picked ?? (fallback ? { flowId: fallback.id, fromRun: false } : null);
  // 보는 실행의 흐름이 지금 바로 실행할 수 없는 흐름이어도(라벨 트리거 등) 고르기에 보인다
  const extra = [source?.flowId, run?.flowId].filter((id): id is string => Boolean(id) && !runnable.some((f) => f.id === id));
  const options = [...new Set(extra)].map((id) => ({ id, name: id === run?.flowId ? run.flowName : id })).concat(runnable);

  if (flows.error) return <ErrorBox error={flows.error} onRetry={flows.reload} />;
  if (!flows.data) return <p className="muted">불러오는 중…</p>;
  if (!source) {
    return (
      <p className="muted" data-testid="issue-no-flows">
        바로 실행할 수 있는 흐름이 없습니다(라벨 트리거 흐름은 라벨로 시작합니다). <GuardedLink href="/flows/">흐름</GuardedLink>에서 만드세요.
      </p>
    );
  }
  const fromRun = source.fromRun && run !== null && run.flowId === source.flowId;
  const picker = (
    <span className="row issue-flow-picker">
      <label htmlFor="issue-run-flow" className="small">
        흐름
      </label>
      <select
        id="issue-run-flow"
        data-testid="issue-run-flow"
        value={source.flowId}
        onChange={(e) => {
          setSelected(null);
          // 보는 실행의 흐름으로 돌아오면 그 실행의 그래프와 상태 색으로
          setPicked({ flowId: e.target.value, fromRun: run !== null && e.target.value === run.flowId });
        }}
      >
        {options.map((f) => (
          <option key={f.id} value={f.id}>
            {f.name}
            {f.id === lastFlowId ? " (지난번에 쓴 흐름)" : ""}
          </option>
        ))}
      </select>
    </span>
  );
  const active = run !== null && !isTerminalRun(run.status);
  return (
    <div data-testid="issue-workspace">
      <IssueFlowEditor
        key={`${source.flowId}:${fromRun ? "run" : "flow"}`}
        flowId={source.flowId}
        target={{
          repo,
          issue,
          picker,
          initialGraph: fromRun ? run.graph : undefined,
          overlay: fromRun ? { statusByNode, iterationByNode, loops: run.loops } : undefined,
          runBlocked: active ? "이번 실행이 끝나야(또는 취소해야) 새로 실행할 수 있습니다" : null,
          selectedNodeId: selected,
          onSelectNode: setSelected,
          afterToolbar: shown && (
            <>
              {actionError && <Notice tone="warn">{actionError}</Notice>}
              <RunApprovals run={shown.run} dispatch={shown.dispatch} refresh={shown.refresh} onError={setActionError} />
            </>
          ),
          nodeResult: fromRun ? (nodeId) => <NodeRunResult run={run} nodeId={nodeId} /> : undefined,
          footer: shown ? <RunSummary shown={shown} selected={selected} onSelect={setSelected} onError={setActionError} /> : (
            <p className="muted small" data-testid="issue-no-runs">
              아직 이 이슈로 돌린 실행이 없습니다. 흐름을 고르고 필요하면 캔버스에서 고친 뒤 <strong>▶ 이대로 실행</strong>하세요.
            </p>
          ),
          onStarted,
        }}
      />
    </div>
  );
}

/** 캔버스 아래 "이번 실행": 상태·취소, 시각·비용, 진행 단계 줄, 단계 표, 로그. */
function RunSummary({
  shown,
  selected,
  onSelect,
  onError,
}: {
  shown: ShownRun;
  selected: string | null;
  onSelect: (nodeId: string | null) => void;
  onError: (message: string | null) => void;
}) {
  const nodeTypes = useNodeTypes();
  const { run } = shown;
  const stages = stageLine(run, nodeTypes.data?.index);
  return (
    <section className="issue-run-summary" data-testid="run-detail" data-run={run.id}>
      <div className="page-head">
        <div>
          <h2>
            이번 실행: {run.flowName} <span className="muted small">v{run.flowVersion}</span>
          </h2>
          <RunFacts run={run} />
        </div>
        <div className="row">
          <RunStatusControls run={run} stream={shown.stream} dispatch={shown.dispatch} refresh={shown.refresh} onError={onError} />
        </div>
      </div>
      {stages.length > 0 && (
        <ol className="stage-line" aria-label="진행 단계" data-testid="stage-line">
          {stages.map((stage, i) => (
            <Fragment key={stage.nodeId}>
              {i > 0 && (
                <li className="stage-arrow" aria-hidden="true">
                  →
                </li>
              )}
              <li className={`stage tone-${toneOf(stage.status)}`} data-status={stage.status} data-node={stage.nodeId}>
                <span aria-hidden="true">{STATUS_MARKS[stage.status] ?? "·"}</span> {stage.title}
              </li>
            </Fragment>
          ))}
        </ol>
      )}
      <StepTable steps={run.steps} onSelect={onSelect} below />
      {run.workDirRemoved && <p className="muted small">보관 기간이 지나 작업 폴더를 지웠습니다.</p>}
      <LogPanel logs={shown.logs} dropped={shown.droppedLogs} selectedNode={selected} onClearFilter={() => onSelect(null)} />
    </section>
  );
}
