"use client";

// 이슈 상세(설계 `docs/specs/2026-12-14-repo-workspace.md`): 이슈 머리, [흐름 실행], 진행 단계 줄, 지금 보는 실행(캔버스·승인 상자),
// 이 이슈의 실행 기록, 이슈 본문(접힘). 이슈 글은 신뢰하지 않는 글이라 글자로만 그린다.

import { Fragment, useEffect, useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { checksHref, missingChecks } from "@/components/ChecksConfigDialog";
import { ErrorBox, Notice, StatusBadge, useNodeTypes } from "@/components/common";
import { IssueFlowEditor } from "@/components/FlowEditor";
import { Markdown } from "@/components/Markdown";
import { NewDesignView } from "@/components/NewDesignView";
import { issueDesignHref, issueHref, rememberRepo, repoHref } from "@/components/RepoLayout";
import { IssueRunDialog, PhaseBadge, phaseOf } from "@/components/RepoIssuesView";
import { RunDetailView } from "@/components/RunDetailView";
import { ExternalLink } from "@/components/RunValues";
import { useApi } from "@/components/SessionProvider";
import { formatTime, toneOf } from "@/lib/format";
import { specOf, type NodeTypeIndex } from "@/lib/graph";
import { useInterval, useLoad } from "@/lib/hooks";
import type { IssueDetail, IssueRun } from "@/lib/types";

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
export function stageLine(run: IssueRun, index: NodeTypeIndex | undefined): { nodeId: string; title: string; status: string }[] {
  return (run.steps ?? [])
    .filter((step) => !HIDDEN_PREFIXES.some((prefix) => step.nodeType.startsWith(prefix)))
    .map((step) => ({
      nodeId: step.nodeId,
      title: (index && specOf(index, { type: step.nodeType, typeVersion: step.typeVersion })?.title) || step.nodeId,
      status: step.status,
    }));
}

export function IssueDetailView({ repoId, number, runId }: { repoId: string; number: number; runId: string | null }) {
  const api = useApi();
  const nodeTypes = useNodeTypes();
  const [running, setRunning] = useState(false);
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
  const stages = selected ? stageLine(selected, nodeTypes.data?.index) : [];
  return (
    <main className="issue-detail" data-testid="issue-detail" data-issue={issue.number}>
      <p className="small breadcrumb">
        <GuardedLink href={repoHref(repoId)}>{repo.repo}</GuardedLink> <span className="muted">›</span> #{issue.number}
      </p>
      <div className="page-head">
        <div>
          <h1 className="issue-heading">
            <span className="muted">#{issue.number}</span> <span className="issue-title">{issue.title}</span>
          </h1>
          <p className="muted small">
            <PhaseBadge phase={phaseOf(issue)} />
            {issue.state === "closed" && <span className="badge tone-muted">닫힘</span>}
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
        </div>
        <div className="row">
          <GuardedLink href={issueDesignHref(repoId, number)} className="btn" testId="issue-design">
            설계 시작
          </GuardedLink>
          <button type="button" className="btn btn-primary" onClick={() => setRunning(true)} data-testid="issue-run">
            흐름 실행
          </button>
        </div>
      </div>

      {missingChecks(repo) && (
        <Notice tone="warn">
          <span data-testid="issue-checks-missing">
            이 레포는 검사 설정이 없어 <strong>검사 실행</strong>이 있는 흐름(구현 흐름)은 검사 단계에서 멈춥니다.{" "}
            <GuardedLink href={checksHref(repo.id)}>검사 설정 정하기</GuardedLink>
          </span>
        </Notice>
      )}

      <details className="issue-body" open={runs.length === 0} data-testid="issue-body">
        <summary>이슈 내용</summary>
        {issue.body.trim() ? <Markdown text={issue.body} /> : <p className="muted small">본문이 없습니다.</p>}
      </details>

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

      {shownRunId ? (
        <RunDetailView key={shownRunId} runId={shownRunId} embedded onChange={detail.reload} />
      ) : (
        <p className="muted" data-testid="issue-no-runs">
          아직 이 이슈로 돌린 실행이 없습니다. <strong>설계 시작</strong>이나 <strong>흐름 실행</strong>으로 시작하세요.
        </p>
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

      {running && (
        <IssueRunDialog repoId={repoId} repo={repo.repo} issue={issue} lastFlowId={runs[0]?.flowId ?? null} onClose={() => setRunning(false)} />
      )}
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

/** 이슈 화면의 흐름 실행: 고른 흐름을 캔버스로 열어, 노드를 더하고 고친 그래프로 이번 실행만 시작한다. */
export function IssueFlowRunView({ repoId, number, flowId }: { repoId: string; number: number; flowId: string }) {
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
    <div data-testid="issue-flow-run">
      <p className="small breadcrumb">
        <GuardedLink href={repoHref(repoId)}>{repo.repo}</GuardedLink> <span className="muted">›</span>{" "}
        <GuardedLink href={issueHref(repoId, number)}>#{issue.number}</GuardedLink> <span className="muted">›</span> 흐름 실행{" "}
        <span className="issue-title muted">{issue.title}</span>
      </p>
      <IssueFlowEditor flowId={flowId} target={{ repoId, repo: repo.repo, issue: issue.number }} />
    </div>
  );
}
