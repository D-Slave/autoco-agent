"use client";

// 레포 작업 공간(설계 `docs/specs/2026-12-14-repo-workspace.md`): 왼쪽에 등록한 레포 목록(승인 대기·진행 중 수),
// 오른쪽에 고른 레포의 이슈 목록 → 이슈 상세. 첫 화면(`/`)도 여기로 온다.

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, type ReactNode } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox } from "@/components/common";
import { useRepos } from "@/components/RepoInput";
import { SetupBanner } from "@/components/SetupView";
import { useInterval } from "@/lib/hooks";
import type { Repo } from "@/lib/types";

const CHANGED = "autoco:repos-changed";
const LAST_REPO = "autoco.lastRepo";
const POLL_MS = 15_000;

/** 레포를 더하거나 지웠을 때 왼쪽 목록을 다시 읽게 한다. */
export function reposChanged(): void {
  window.dispatchEvent(new Event(CHANGED));
}

export function rememberRepo(id: string): void {
  try {
    window.localStorage.setItem(LAST_REPO, id);
  } catch {
    // 저장소를 못 쓰면 기억하지 않는다
  }
}

function lastRepo(): string | null {
  try {
    return window.localStorage.getItem(LAST_REPO);
  } catch {
    return null;
  }
}

export function repoHref(id: string): string {
  return `/repos/detail/?id=${encodeURIComponent(id)}`;
}

export function issueHref(repoId: string, number: number, runId?: string): string {
  const run = runId ? `&run=${encodeURIComponent(runId)}` : "";
  return `/repos/issue/?id=${encodeURIComponent(repoId)}&n=${number}${run}`;
}

/** 이슈 화면에 그 흐름의 캔버스를 열어 둔 채로(이번 실행에만 고쳐 실행한다). */
export function issueEditHref(repoId: string, number: number, flowId: string): string {
  return `${issueHref(repoId, number)}&edit=${encodeURIComponent(flowId)}`;
}

/** 이슈 화면에서 여는 설계 시작(레포·이슈 고정). */
export function issueDesignHref(repoId: string, number: number): string {
  return `/repos/design/?id=${encodeURIComponent(repoId)}&n=${number}`;
}

function shortName(repo: string): { owner: string; name: string } {
  const [owner, name] = repo.split("/");
  return { owner: owner ?? "", name: name ?? repo };
}

function Sidebar({ repos, activeId }: { repos: Repo[]; activeId: string | null }) {
  return (
    <nav className="repo-side" aria-label="레포 목록" data-testid="repo-side">
      <h2 className="repo-side-title">레포</h2>
      {repos.length === 0 && <p className="muted small">등록한 레포가 없습니다.</p>}
      <ul>
        {repos.map((repo) => {
          const { owner, name } = shortName(repo.repo);
          const waiting = repo.runs?.waiting ?? 0;
          const active = repo.runs?.active ?? 0;
          return (
            <li key={repo.id}>
              <GuardedLink href={repoHref(repo.id)} className={repo.id === activeId ? "repo-side-link active" : "repo-side-link"} testId="repo-side-link">
                <span className="repo-side-name" data-repo={repo.repo}>
                  <strong>{name}</strong>
                  <span className="muted small">{owner}</span>
                </span>
                <span className="repo-side-badges">
                  {waiting > 0 && (
                    <span className="badge tone-warn" title="승인 대기 실행">
                      {waiting}
                    </span>
                  )}
                  {active > 0 && (
                    <span className="badge tone-info" title="진행 중 실행">
                      {active}
                    </span>
                  )}
                </span>
              </GuardedLink>
            </li>
          );
        })}
      </ul>
      <div className="repo-side-actions">
        <GuardedLink href="/repos/manage/?add=1" className="btn btn-small btn-primary">
          + 레포 추가
        </GuardedLink>
        <GuardedLink href="/repos/manage/" className="btn btn-small">
          레포 관리
        </GuardedLink>
      </div>
    </nav>
  );
}

function ActiveSidebar() {
  const pathname = usePathname() ?? "";
  const params = useSearchParams();
  const repos = useRepos();
  useInterval(repos.reload, POLL_MS);
  useEffect(() => {
    const reload = () => repos.reload();
    window.addEventListener(CHANGED, reload);
    return () => window.removeEventListener(CHANGED, reload);
  }, [repos]);
  const activeId = pathname.startsWith("/repos/detail") || pathname.startsWith("/repos/issue") ? params.get("id") : null;
  return (
    <>
      <ErrorBox error={repos.error} onRetry={repos.reload} />
      <Sidebar repos={repos.data?.repos ?? []} activeId={activeId} />
    </>
  );
}

/** 왼쪽 레포 목록 + 본문. */
export function RepoLayout({ children }: { children: ReactNode }) {
  // 이슈 화면은 캔버스가 중심: 왼쪽 레포 목록 없이 넓게(빵부스러기로 레포에 돌아간다)
  if ((usePathname() ?? "").startsWith("/repos/issue")) {
    return (
      <div className="repo-main">
        <SetupBanner />
        {children}
      </div>
    );
  }
  return (
    <div className="repo-layout">
      <aside className="repo-side-wrap">
        <Suspense fallback={null}>
          <ActiveSidebar />
        </Suspense>
      </aside>
      <div className="repo-main">
        <SetupBanner />
        {children}
      </div>
    </div>
  );
}

/** 첫 화면·`/repos/`: 마지막에 본 레포(없으면 첫 레포)의 이슈 목록으로. 레포가 없으면 등록 안내. */
export function RepoHome() {
  const router = useRouter();
  const repos = useRepos();
  const list = repos.data?.repos ?? [];
  const target = list.find((repo) => repo.id === lastRepo()) ?? list[0];
  useEffect(() => {
    if (target) router.replace(repoHref(target.id));
  }, [target, router]);
  if (repos.error) return <ErrorBox error={repos.error} onRetry={repos.reload} />;
  if (!repos.data || target) return <p className="muted">불러오는 중…</p>;
  return (
    <main data-testid="repo-home-empty">
      <h1>레포를 등록하세요</h1>
      <p className="muted">
        흐름을 돌릴 GitHub 레포를 등록하면 왼쪽 목록에 생기고, 레포를 누르면 이슈와 이슈마다 진행 상태를 보며 바로 설계·실행합니다.
      </p>
      <GuardedLink href="/repos/manage/?add=1" className="btn btn-primary">
        + 레포 추가
      </GuardedLink>
    </main>
  );
}
