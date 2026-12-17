"use client";

// 레포별 이슈 보드: GitHub 이슈(읽기만)와 이슈마다 이 컴퓨터에서 돌린 실행. 이슈 행에서 흐름을 골라 바로 실행한다.
// 이슈 제목·라벨은 신뢰하지 않는 글이라 글자로만 보인다.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useEffect, useMemo, useState } from "react";
import { ErrorBox, Notice, StatusBadge, useNodeTypes } from "@/components/common";
import { issueEditHref, issueHref, rememberRepo } from "@/components/RepoLayout";
import { useQuickRun } from "@/components/RunStartDialog";
import { ExternalLink } from "@/components/RunValues";
import { useApi } from "@/components/SessionProvider";
import { formatTime } from "@/lib/format";
import { LABEL_TRIGGER } from "@/lib/graph";
import { useInterval, useLoad } from "@/lib/hooks";
import type { BoardIssue, Flow, FlowSummary, IssueBoard, IssueRun, RunDetail } from "@/lib/types";

export type Phase = "none" | "active" | "waiting" | "done" | "stopped";

export const PHASE_LABELS: Record<Phase, string> = {
  none: "안 건드림",
  active: "진행 중",
  waiting: "승인 대기",
  done: "끝남",
  stopped: "멈춤",
};

const PHASE_TONES: Record<Phase, string> = {
  none: "tone-muted",
  active: "tone-info",
  waiting: "tone-warn",
  done: "tone-ok",
  stopped: "tone-bad",
};

const PHASE_ORDER: Phase[] = ["waiting", "active", "none", "stopped", "done"];
const POLL_MS = 15_000;

/** 이슈의 진행 단계: 가장 최근 실행으로 정한다. */
export function phaseOf(issue: BoardIssue): Phase {
  const latest = issue.runs[0];
  if (!latest) return "none";
  switch (latest.status) {
    case "QUEUED":
    case "RUNNING":
      return "active";
    case "WAITING_HUMAN":
      return "waiting";
    case "SUCCEEDED":
      return "done";
    default:
      return "stopped";
  }
}

/** 가장 최근에 PR을 연 실행의 PR. */
export function latestPr(issue: BoardIssue): IssueRun["pr"] {
  return issue.runs.find((run) => run.pr !== null)?.pr ?? null;
}

/** 진행 단계 배지(이슈 목록·이슈 상세가 같이 쓴다). */
export function PhaseBadge({ phase }: { phase: Phase }) {
  return (
    <span className={`badge ${PHASE_TONES[phase]}`} data-testid="issue-phase" data-phase={phase}>
      {PHASE_LABELS[phase]}
    </span>
  );
}

export function RepoIssuesView({ repoId }: { repoId: string }) {
  const api = useApi();
  const [state, setState] = useState<IssueBoard["state"]>("open");
  const [filter, setFilter] = useState<Phase | "all">("all");
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [target, setTarget] = useState<BoardIssue | null>(null);
  const board = useLoad(`issues:${repoId}:${state}`, () =>
    api.get<IssueBoard>(`/api/repos/${encodeURIComponent(repoId)}/issues?state=${state}`),
  );
  const issues = useMemo(() => board.data?.issues ?? [], [board.data]);
  const counts = useMemo(() => {
    const out: Record<Phase, number> = { none: 0, active: 0, waiting: 0, done: 0, stopped: 0 };
    for (const issue of issues) out[phaseOf(issue)] += 1;
    return out;
  }, [issues]);
  const shown = filter === "all" ? issues : issues.filter((issue) => phaseOf(issue) === filter);
  useInterval(board.reload, counts.active > 0 ? POLL_MS : null);
  useEffect(() => rememberRepo(repoId), [repoId]);

  const toggle = (number: number) =>
    setOpen((current) => {
      const next = new Set(current);
      if (next.has(number)) next.delete(number);
      else next.add(number);
      return next;
    });

  const repo = board.data?.repo;
  return (
    <main>
      <div className="page-head">
        <h1 data-testid="board-repo">{repo?.repo ?? "레포"}</h1>
        {repo && <ExternalLink url={`https://github.com/${repo.repo}/issues`} label="GitHub에서 보기" />}
      </div>
      <p className="muted small">
        GitHub 이슈(최근 갱신 순, 100개까지)와 이 컴퓨터에서 이슈마다 돌린 실행입니다. GitHub에는 읽기만 합니다. 진행 상태는 그 이슈의 가장 최근 실행으로
        정합니다.
      </p>

      <div className="row board-toolbar">
        <label className="row">
          <span className="small">이슈</span>
          <select value={state} onChange={(e) => setState(e.target.value as IssueBoard["state"])} data-testid="board-state">
            <option value="open">열린 이슈</option>
            <option value="closed">닫힌 이슈</option>
            <option value="all">전체</option>
          </select>
        </label>
        <div className="row board-filters" role="group" aria-label="진행 상태로 거르기">
          <button type="button" className={`chip ${filter === "all" ? "chip-on" : ""}`} onClick={() => setFilter("all")}>
            전체 {issues.length}
          </button>
          {PHASE_ORDER.map((phase) => (
            <button
              key={phase}
              type="button"
              className={`chip ${filter === phase ? "chip-on" : ""}`}
              data-phase-filter={phase}
              onClick={() => setFilter(phase)}
            >
              {PHASE_LABELS[phase]} {counts[phase]}
            </button>
          ))}
        </div>
        <button type="button" className="btn btn-small" onClick={board.reload} disabled={board.loading}>
          {board.loading ? "불러오는 중…" : "새로 고침"}
        </button>
      </div>

      <ErrorBox error={board.error} onRetry={board.reload} />
      {board.loading && !board.data && <p className="muted">불러오는 중…</p>}
      {board.data?.truncated && <Notice tone="info">이슈가 100개를 넘어 최근 갱신한 100개만 보입니다.</Notice>}
      {board.data && shown.length === 0 && (
        <p className="muted" data-testid="board-empty">
          {issues.length === 0 ? "이슈가 없습니다." : "이 상태의 이슈가 없습니다."}
        </p>
      )}
      {shown.length > 0 && (
        <table className="table issue-table" data-testid="issue-table">
          <thead>
            <tr>
              <th>이슈</th>
              <th>진행</th>
              <th>최근 실행</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {shown.map((issue) => {
              const phase = phaseOf(issue);
              const latest = issue.runs[0];
              const pr = latestPr(issue);
              const expanded = open.has(issue.number);
              return (
                <Fragment key={issue.number}>
                  <tr data-issue={issue.number} data-phase={phase}>
                    <td>
                      <div>
                        <Link href={issueHref(repoId, issue.number)} className="issue-link" data-testid="issue-open">
                          <span className="muted">#{issue.number}</span> <span className="issue-title">{issue.title}</span>
                        </Link>
                        {issue.state === "closed" && <span className="badge tone-muted">닫힘</span>}
                      </div>
                      <div className="muted small">
                        {issue.labels.map((label) => (
                          <span key={label} className="label-chip">
                            {label}
                          </span>
                        ))}
                        {issue.author && <span>{issue.author}</span>}
                        {issue.updatedAt && <span> · {formatTime(issue.updatedAt)} 갱신</span>}
                      </div>
                    </td>
                    <td>
                      <PhaseBadge phase={phase} />
                      {pr && (
                        <div className="small">
                          <ExternalLink url={pr.url} label={pr.number ? `PR #${pr.number}` : "PR"} />
                        </div>
                      )}
                    </td>
                    <td className="small">
                      {latest ? (
                        <>
                          <Link href={issueHref(repoId, issue.number, latest.id)}>{latest.flowName}</Link>
                          <div className="muted">{formatTime(latest.createdAt)}</div>
                          {issue.runs.length > 1 || expanded ? (
                            <button type="button" className="link-button small" onClick={() => toggle(issue.number)} aria-expanded={expanded}>
                              {expanded ? "기록 접기" : `기록 ${issue.runs.length}개`}
                            </button>
                          ) : null}
                        </>
                      ) : (
                        <span className="muted">없음</span>
                      )}
                    </td>
                    <td className="row end">
                      {phase === "waiting" && latest && (
                        <Link href={issueHref(repoId, issue.number, latest.id)} className="btn btn-small btn-primary" data-testid="issue-approve">
                          승인하러
                        </Link>
                      )}
                      {phase === "active" && latest && (
                        <Link href={issueHref(repoId, issue.number, latest.id)} className="btn btn-small">
                          보기
                        </Link>
                      )}
                      <button
                        type="button"
                        className={`btn btn-small ${phase === "none" ? "btn-primary" : ""}`}
                        onClick={() => setTarget(issue)}
                        data-testid="issue-run"
                      >
                        실행
                      </button>
                    </td>
                  </tr>
                  {expanded && (
                    <tr className="issue-history" data-history={issue.number}>
                      <td colSpan={4}>
                        <ul className="step-list">
                          {issue.runs.map((run) => (
                            <li key={run.id}>
                              <StatusBadge status={run.status} /> <Link href={issueHref(repoId, issue.number, run.id)}>{run.flowName}</Link>{" "}
                              <span className="muted small">{formatTime(run.createdAt)}</span>
                              {run.pr && (
                                <span className="small">
                                  {" "}
                                  · <ExternalLink url={run.pr.url} label={run.pr.number ? `PR #${run.pr.number}` : "PR"} />
                                </span>
                              )}
                            </li>
                          ))}
                        </ul>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      )}

      {target && repo && (
        <IssueRunDialog
          repoId={repoId}
          repo={repo.repo}
          issue={target}
          lastFlowId={target.runs[0]?.flowId ?? null}
          onClose={() => setTarget(null)}
        />
      )}
    </main>
  );
}

/** 이슈로 실행: 흐름을 고르면 그 흐름을 이슈 화면의 캔버스로 연다(노드를 더하고 고쳐 이번 실행에만 반영한 뒤 실행). */
/** 사람이 바로 실행할 수 있는 흐름: 검증을 통과했고 라벨 트리거가 아닌 것. */
export function runnableFlows(flows: FlowSummary[]): FlowSummary[] {
  return flows.filter((f) => f.valid && f.trigger !== LABEL_TRIGGER);
}

/** 이슈 목록의 실행: 흐름을 누르면 레포·이슈 번호를 채워 바로 시작하고 이슈 화면에서 그 실행을 본다. "고쳐서 실행"은 이슈 화면에 캔버스를 연다. */
export function IssueRunDialog({
  repoId,
  repo,
  issue,
  lastFlowId,
  onClose,
}: {
  repoId: string;
  repo: string;
  issue: BoardIssue;
  lastFlowId: string | null;
  onClose: () => void;
}) {
  const api = useApi();
  const router = useRouter();
  const nodeTypes = useNodeTypes();
  const flows = useLoad("flows", () => api.get<{ flows: FlowSummary[] }>("/api/flows"));
  const [busy, setBusy] = useState<string | null>(null);
  const quick = useQuickRun((run: RunDetail) => router.push(issueHref(repoId, issue.number, run.id)));
  const runnable = runnableFlows(flows.data?.flows ?? []);
  const ordered = [...runnable].sort((a, b) => Number(b.id === lastFlowId) - Number(a.id === lastFlowId));

  const pick = async (summary: FlowSummary) => {
    if (!nodeTypes.data) return;
    setBusy(summary.id);
    try {
      const flow = await api.get<Flow>(`/api/flows/${encodeURIComponent(summary.id)}`);
      await quick.start({ flowId: flow.id, flowName: flow.name, graph: flow.graph, index: nodeTypes.data.index, initialValues: { repo, issue: issue.number } });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="dialog-backdrop" role="presentation" onClick={onClose}>
      <div
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="issue-run-title"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
        }}
      >
        <h2 id="issue-run-title">흐름 골라 실행</h2>
        <p className="muted">
          {repo} #{issue.number} <span className="issue-title">{issue.title}</span>
        </p>
        <ErrorBox error={flows.error} onRetry={flows.reload} />
        {flows.data && ordered.length === 0 && (
          <p className="muted">
            바로 실행할 수 있는 흐름이 없습니다(라벨 트리거 흐름은 라벨로 시작합니다). <Link href="/flows/">흐름</Link>에서 만드세요.
          </p>
        )}
        {quick.view}
        <ul className="flow-pick" data-testid="flow-pick">
          {ordered.map((summary) => (
            <li key={summary.id}>
              <button
                type="button"
                className="btn flow-pick-item"
                onClick={() => void pick(summary)}
                disabled={busy !== null || !nodeTypes.data}
                title={`${repo} #${issue.number}로 바로 실행합니다`}
              >
                <strong>{summary.name}</strong>
                {summary.id === lastFlowId && <span className="muted small"> · 지난번에 쓴 흐름</span>}
                {busy === summary.id && <span className="muted small"> 시작하는 중…</span>}
              </button>
              <Link href={issueEditHref(repoId, issue.number, summary.id)} className="small" data-testid="flow-pick-edit">
                고쳐서 실행
              </Link>
            </li>
          ))}
        </ul>
        <div className="row end">
          <button type="button" className="btn" onClick={onClose}>
            닫기
          </button>
        </div>
      </div>
    </div>
  );
}
