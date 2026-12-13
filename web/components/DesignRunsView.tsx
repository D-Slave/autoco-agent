"use client";

import { GuardedLink } from "@/components/AppShell";
import { ErrorBox, StatusBadge } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { formatTime, safeHttpsUrl } from "@/lib/format";
import { useInterval, useLoad } from "@/lib/hooks";
import { isTerminalRun, type DesignRunSummary } from "@/lib/types";

function target(inputs: Record<string, unknown>): string {
  const repo = typeof inputs.repo === "string" ? inputs.repo : "";
  const issue = typeof inputs.issue === "number" ? `#${inputs.issue}` : "";
  return [repo, issue].filter(Boolean).join(" ") || "-";
}

/** 설계 기록: `ai.design` 단계가 있는 실행. 설계 제목·스킬 이름은 신뢰하지 않는 글(텍스트로만). */
export function DesignRunsView() {
  const api = useApi();
  const runs = useLoad("design-runs", () => api.get<{ runs: DesignRunSummary[] }>("/api/design/runs?limit=50"));
  const list = runs.data?.runs ?? [];
  useInterval(runs.reload, list.some((r) => !isTerminalRun(r.status)) ? 4000 : null);

  return (
    <main>
      <div className="page-head">
        <h1>설계 기록</h1>
        <GuardedLink href="/design/new/" className="btn btn-primary">
          새 설계
        </GuardedLink>
      </div>
      <ErrorBox error={runs.error} onRetry={runs.reload} />
      {runs.loading && !runs.data && <p className="muted">불러오는 중…</p>}
      {runs.data && list.length === 0 && (
        <div className="empty" data-testid="design-runs-empty">
          <h2>아직 설계가 없습니다</h2>
          <p>
            레포 이슈 화면의 <strong>설계 시작</strong>이나 <GuardedLink href="/design/new/">새 설계</GuardedLink>에서 시작하세요.
          </p>
        </div>
      )}
      {list.length > 0 && (
        <table className="table" data-testid="design-run-table">
          <thead>
            <tr>
              <th>만든 시각</th>
              <th>레포·이슈</th>
              <th>상태</th>
              <th>설계 제목</th>
              <th>스킬</th>
              <th>PR</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {list.map((run) => {
              const pr = safeHttpsUrl(run.prUrl);
              return (
                <tr key={run.id} data-run={run.id}>
                  <td>{formatTime(run.createdAt)}</td>
                  <td>{target(run.inputs)}</td>
                  <td>
                    <StatusBadge status={run.status} />
                  </td>
                  <td>
                    <GuardedLink href={`/runs/detail/?id=${encodeURIComponent(run.id)}`}>
                      {run.designTitle ?? <span className="muted">(제목 없음)</span>}
                    </GuardedLink>
                    <div className="muted small">{run.flowName}</div>
                  </td>
                  <td className="small" data-testid="design-run-skills">
                    {run.skills.length === 0 ? (
                      <span className="muted">기본만</span>
                    ) : (
                      run.skills.map((skill, i) => (
                        <span key={`${skill.id}-${i}`} className={skill.available ? "skill-tag" : "skill-tag skill-tag-gone"} title={skill.available ? undefined : "지금은 쓸 수 없음"}>
                          {skill.name}
                        </span>
                      ))
                    )}
                  </td>
                  <td>
                    {pr ? (
                      <a href={pr} target="_blank" rel="noopener noreferrer">
                        PR 열기
                      </a>
                    ) : (
                      <span className="muted">-</span>
                    )}
                  </td>
                  <td>
                    <GuardedLink href={`/design/new/?rerun=${encodeURIComponent(run.id)}`} className="btn btn-small">
                      같은 설정으로 다시
                    </GuardedLink>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </main>
  );
}
