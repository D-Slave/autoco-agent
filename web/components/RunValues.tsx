"use client";

// 단계 출력 값 그리기(P0 API 4장·P1 API 3.3). 이슈·설계·모델 요약·리뷰 지적·검사 출력·diff는 신뢰하지 않는 글이라 텍스트로만 보인다.

import { useState } from "react";
import { Markdown } from "@/components/Markdown";
import { useApi } from "@/components/SessionProvider";
import { ApiError, errorText, isRecord } from "@/lib/api";
import { safeHttpsUrl } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import type { ChangedFile, CheckResult, FileDiffText } from "@/lib/types";

function str(value: unknown): string {
  return typeof value === "string" ? value : typeof value === "number" ? String(value) : "";
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function shortSha(value: unknown): string {
  return str(value).slice(0, 7);
}

export function ExternalLink({ url, label }: { url: unknown; label: string }) {
  const safe = safeHttpsUrl(url);
  if (!safe) return <span>{label || str(url)}</span>;
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer">
      {label || safe}
    </a>
  );
}

/** 단계 하나의 위치(diff를 서버에서 읽을 때). 없으면 diff 단추를 보이지 않는다. */
export interface StepRef {
  runId: string;
  stepId: string;
  workDirRemoved: boolean;
}

/** 출력 값 하나. 모르는 타입은 JSON 글로. */
export function OutputValue({ type, value, step }: { type: string; value: unknown; step?: StepRef }) {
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
    case "spec":
      return <SpecView value={value} />;
    case "approval":
      return (
        <p>
          {value.approved === true ? "승인" : "반려"}
          {str(value.note) && <span className="pre"> · {str(value.note)}</span>}
        </p>
      );
    case "pr":
      return <PrView value={value} />;
    case "change":
      return <ChangeView value={value} step={step} />;
    case "feedback":
      return <FeedbackView value={value} />;
    default:
      return <pre className="pre-block">{JSON.stringify(value, null, 2)}</pre>;
  }
}

function SpecView({ value }: { value: Record<string, unknown> }) {
  const tasks = Array.isArray(value.tasks) ? value.tasks.filter(isRecord) : [];
  const report = str(value.report).trim();
  const hasReport = report.length > 0;
  return (
    <div className="spec-view">
      <p>
        <strong>{str(value.title)}</strong> {str(value.runner) && <span className="muted small">({str(value.runner)})</span>}
      </p>
      {hasReport ? (
        <Markdown text={report} testId="spec-report" />
      ) : (
        <p className="muted small" data-testid="spec-no-report">
          사람용 요약이 없어 상세 설계를 바로 보입니다.
        </p>
      )}
      {tasks.length > 0 && (
        <details open={!hasReport} data-testid="spec-tasks">
          <summary>태스크 {tasks.length}개</summary>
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
        </details>
      )}
      <details open={!hasReport} data-testid="spec-detail">
        <summary>상세 설계</summary>
        <Markdown text={str(value.markdown)} testId="spec-markdown" />
      </details>
    </div>
  );
}

function checksOf(value: unknown): { checkedSha: string; passed: boolean; results: CheckResult[] } | null {
  if (!isRecord(value)) return null;
  const results = Array.isArray(value.results) ? value.results.filter(isRecord) : [];
  return {
    checkedSha: str(value.checkedSha),
    passed: value.passed === true,
    results: results.map((r) => ({ name: str(r.name), passed: r.passed === true, durationMs: num(r.durationMs) ?? undefined })),
  };
}

function filesOf(value: unknown): ChangedFile[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord).map((f) => ({
    path: str(f.path),
    added: num(f.added) ?? 0,
    removed: num(f.removed) ?? 0,
    status: str(f.status) || "modified",
    binary: f.binary === true,
  }));
}

const FILE_STATUS_LABELS: Record<string, string> = {
  added: "추가",
  modified: "수정",
  deleted: "삭제",
  renamed: "이름 바꿈",
};

/** `change`: 브랜치·커밋, 모델 요약, 민감 경로, 바뀐 파일(누르면 diff), 로컬 검사. */
export function ChangeView({ value, step }: { value: Record<string, unknown>; step?: StepRef }) {
  const files = filesOf(value.files);
  const truncated = num(value.truncatedFiles) ?? 0;
  const sensitivePaths = Array.isArray(value.sensitivePaths) ? value.sensitivePaths.map(str).filter(Boolean) : [];
  const checks = checksOf(value.checks);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="change-view" data-testid="change-view">
      <p className="small">
        <code>{str(value.branch)}</code> · <code>{shortSha(value.baseSha)}</code>..<code>{shortSha(value.headSha)}</code>
        {str(value.baseBranch) && <span className="muted"> (기본 {str(value.baseBranch)})</span>}
      </p>
      {value.sensitive === true && (
        <div className="alert alert-warn" data-testid="sensitive-change">
          민감한 경로를 바꿨습니다. PR은 사람 승인이 있을 때만 열고, 병합 노드는 거부합니다: {sensitivePaths.join(", ") || "(목록 없음)"}
        </div>
      )}
      {str(value.summary) && <pre className="pre-block">{str(value.summary)}</pre>}
      <table className="table compact" data-testid="change-files">
        <thead>
          <tr>
            <th>파일</th>
            <th>상태</th>
            <th>줄</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {files.map((file) => (
            <tr key={file.path} data-file={file.path}>
              <td>
                <code>{file.path}</code>
              </td>
              <td>{FILE_STATUS_LABELS[file.status] ?? file.status}</td>
              <td className="small">
                <span className="diff-add-text">+{file.added}</span> <span className="diff-del-text">−{file.removed}</span>
              </td>
              <td>
                {step && !step.workDirRemoved && (
                  <button type="button" className="btn btn-small" onClick={() => setOpen(open === file.path ? null : file.path)}>
                    {open === file.path ? "diff 닫기" : "diff"}
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {truncated > 0 && <p className="muted small">파일 {truncated}개는 목록에서 뺐습니다.</p>}
      {step?.workDirRemoved && <p className="muted small">작업 폴더를 지워 diff는 볼 수 없습니다.</p>}
      {step && open && <FileDiff step={step} path={open} />}
      {checks && (
        <p className="small" data-testid="change-checks">
          로컬 검사: {checks.passed ? <span className="badge tone-ok">통과</span> : <span className="badge tone-bad">실패</span>}{" "}
          <span className="muted">
            커밋 <code>{shortSha(checks.checkedSha)}</code>
            {checks.checkedSha && checks.checkedSha !== str(value.headSha) && " (지금 머리 커밋과 다름)"}
          </span>{" "}
          {checks.results.map((r) => `${r.name} ${r.passed ? "통과" : "실패"}`).join(" · ")}
        </p>
      )}
    </div>
  );
}

/** 줄 머리글자로 나눈 diff 줄(색만 다르고 모두 텍스트). */
export function diffLineClass(line: string): string {
  if (line.startsWith("+++") || line.startsWith("---")) return "diff-file";
  if (line.startsWith("@@")) return "diff-hunk";
  if (line.startsWith("+")) return "diff-add";
  if (line.startsWith("-")) return "diff-del";
  return "diff-ctx";
}

export function DiffText({ text }: { text: string }) {
  const lines = text.replace(/\n$/, "").split("\n");
  return (
    <pre className="pre-block diff" data-testid="diff-text">
      {lines.map((line, i) => (
        <span key={i} className={diffLineClass(line)}>
          {line}
          {"\n"}
        </span>
      ))}
    </pre>
  );
}

function FileDiff({ step, path }: { step: StepRef; path: string }) {
  const api = useApi();
  const url = `/api/runs/${encodeURIComponent(step.runId)}/steps/${encodeURIComponent(step.stepId)}/diff?path=${encodeURIComponent(path)}`;
  const diff = useLoad<FileDiffText>(url, () => api.get<FileDiffText>(url));
  if (diff.error) {
    const removed = diff.error instanceof ApiError && diff.error.code === "WORKDIR_REMOVED";
    return <p className="muted small">{removed ? "작업 폴더를 지워 diff를 볼 수 없습니다." : errorText(diff.error)}</p>;
  }
  if (!diff.data) return <p className="muted small">diff를 읽는 중…</p>;
  return (
    <div className="file-diff" data-testid="file-diff">
      <p className="small">
        <code>{path}</code>
        {diff.data.truncated && <span className="muted"> · 256KB에서 잘랐습니다</span>}
      </p>
      {diff.data.diff ? <DiffText text={diff.data.diff} /> : <p className="muted small">글로 보일 수 있는 변경이 없습니다(바이너리이거나 모드만 바뀜).</p>}
    </div>
  );
}

const FEEDBACK_SOURCES: Record<string, string> = {
  review: "리뷰",
  checks: "검사",
  human: "사람",
  ci: "CI",
  github: "GitHub 리뷰",
};

const SEVERITY: Record<string, { label: string; tone: string }> = {
  blocker: { label: "막음", tone: "bad" },
  major: { label: "중요", tone: "warn" },
  minor: { label: "사소", tone: "muted" },
};

/** `feedback`: 출처·요약·지적 목록(경로·줄·심각도·내용). */
export function FeedbackView({ value }: { value: Record<string, unknown> }) {
  const items = Array.isArray(value.items) ? value.items.filter(isRecord) : [];
  return (
    <div className="feedback-view" data-testid="feedback-view">
      <p className="small">
        <span className="badge tone-neutral">{FEEDBACK_SOURCES[str(value.source)] ?? str(value.source)}</span>{" "}
        {num(value.iteration) !== null && (num(value.iteration) as number) > 0 && <span className="muted">되돌림 {str(value.iteration)}번째 · </span>}
        지적 {items.length}개
      </p>
      {str(value.summary) && <p className="pre">{str(value.summary)}</p>}
      {items.length > 0 && (
        <ul className="feedback-items">
          {items.map((item, i) => {
            const severity = SEVERITY[str(item.severity)];
            const where = str(item.path) ? `${str(item.path)}${num(item.line) !== null ? `:${str(item.line)}` : ""}` : "";
            return (
              <li key={i} data-severity={str(item.severity) || undefined}>
                {severity && <span className={`badge tone-${severity.tone}`}>{severity.label}</span>} {where && <code>{where}</code>}
                {str(item.author) && <span className="muted small"> {str(item.author)}</span>}
                <pre className="pre-block small">{str(item.text)}</pre>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

/** `pr`: 링크·브랜치·머리 커밋, 로컬 검사·CI·병합(v3 이후 칸은 있을 때만). */
export function PrView({ value }: { value: Record<string, unknown> }) {
  const local = checksOf(value.localChecks);
  const ci = isRecord(value.ci) ? value.ci : null;
  const ciChecks = ci && Array.isArray(ci.checks) ? ci.checks.filter(isRecord) : [];
  return (
    <div className="pr-view">
      <p>
        <ExternalLink url={value.url} label={`PR #${str(value.number)}`} /> <code>{str(value.branch)}</code>
        {str(value.headSha) && (
          <span className="muted small">
            {" "}
            · 머리 <code>{shortSha(value.headSha)}</code>
          </span>
        )}
        {value.merged === true && <span className="badge tone-ok">병합됨</span>}
        {value.sensitive === true && <span className="badge tone-warn">민감 경로</span>}
      </p>
      {local && (
        <p className="small">
          로컬 검사 {local.passed ? <span className="badge tone-ok">통과</span> : <span className="badge tone-bad">실패</span>} <code>{shortSha(local.checkedSha)}</code>
        </p>
      )}
      {ci && (
        <p className="small" data-testid="pr-ci">
          GitHub 검사 {ci.passed === true ? <span className="badge tone-ok">통과</span> : <span className="badge tone-bad">실패</span>}{" "}
          {ciChecks.map((c) => `${str(c.name)}(${str(c.conclusion)})`).join(" · ")}
        </p>
      )}
      {str(value.mergeCommit) && (
        <p className="small">
          병합 커밋 <code>{shortSha(value.mergeCommit)}</code>
        </p>
      )}
    </div>
  );
}

export function formatMs(ms: number | null | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms)) return "-";
  if (ms < 1000) return `${ms}ms`;
  const seconds = Math.round(ms / 100) / 10;
  return seconds < 60 ? `${seconds}초` : `${Math.floor(seconds / 60)}분 ${Math.round(seconds % 60)}초`;
}

/** 검사 결과(명령별 통과·실패, 출력 끝). 서버(검사 출력 API)에서 읽는다. */
export function CheckResults({ runId, stepId }: { runId: string; stepId: string }) {
  const api = useApi();
  const url = `/api/runs/${encodeURIComponent(runId)}/steps/${encodeURIComponent(stepId)}/checks`;
  const checks = useLoad<{ results: CheckResult[] }>(url, () => api.get<{ results: CheckResult[] }>(url));
  if (checks.error) return <p className="muted small">{errorText(checks.error)}</p>;
  if (!checks.data) return <p className="muted small">검사 결과를 읽는 중…</p>;
  return <CheckResultList results={checks.data.results} />;
}

export function CheckResultList({ results }: { results: CheckResult[] }) {
  if (results.length === 0) return <p className="muted small">검사 결과가 없습니다.</p>;
  return (
    <ul className="check-results" data-testid="check-results">
      {results.map((r, i) => (
        <li key={i} data-passed={r.passed ? "true" : "false"}>
          <details open={!r.passed}>
            <summary>
              {r.passed ? <span className="badge tone-ok">통과</span> : <span className="badge tone-bad">실패</span>}{" "}
              {r.phase === "setup" && <span className="muted small">준비 · </span>}
              {r.name}{" "}
              <span className="muted small">
                {r.timedOut ? "시간 초과" : r.exitCode !== null && r.exitCode !== undefined ? `종료 코드 ${r.exitCode}` : ""} · {formatMs(r.durationMs)}
              </span>
            </summary>
            {r.outputTail ? <pre className="pre-block small">{r.outputTail}</pre> : <p className="muted small">출력 없음</p>}
          </details>
        </li>
      ))}
    </ul>
  );
}
