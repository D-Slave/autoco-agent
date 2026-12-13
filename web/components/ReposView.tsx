"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ChecksConfigDialog } from "@/components/ChecksConfigDialog";
import { ErrorBox, Notice } from "@/components/common";
import { useRepos } from "@/components/RepoInput";
import { reposChanged } from "@/components/RepoLayout";
import { useApi } from "@/components/SessionProvider";
import { RepoCheckList } from "@/components/SetupView";
import { errorText } from "@/lib/api";
import { formatTime } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import { lastCheckText, shortPath, validRepo } from "@/lib/repos";
import type { FolderListing, Repo, RepoCheckResult, RepoInspect } from "@/lib/types";

/**
 * 레포 화면(설계 P4 4.4): 등록한 레포 표와 레포 추가(owner/name 또는 내 컴퓨터의 레포 폴더).
 * 로컬 폴더는 서버가 파일로 읽기만 한다(그 폴더에서 git·실행을 하지 않는다). 경로·이름은 텍스트로만 그린다.
 */
export function ReposView({ startAdding = false, startChecks = null }: { startAdding?: boolean; startChecks?: string | null }) {
  const api = useApi();
  const repos = useRepos();
  const [adding, setAdding] = useState(startAdding);
  const [configuring, setConfiguring] = useState<string | null>(startChecks);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [checked, setChecked] = useState<{ id: string; result: RepoCheckResult } | null>(null);
  const list = repos.data?.repos ?? [];
  const configRepo = list.find((r) => r.id === configuring) ?? null;

  const check = async (repo: Repo) => {
    setBusy(repo.id);
    setError(null);
    try {
      const body = await api.post<{ result: RepoCheckResult; repo: Repo | null }>(`/api/repos/${encodeURIComponent(repo.id)}/check`, {});
      setChecked({ id: repo.id, result: body.result });
      const saved = body.repo;
      if (saved) repos.setData((current) => (current ? { repos: current.repos.map((r) => (r.id === saved.id ? saved : r)) } : current));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  };

  const remove = async (repo: Repo) => {
    if (!window.confirm(`${repo.repo}를 목록에서 지울까요? (GitHub 레포와 로컬 폴더는 그대로입니다)`)) return;
    setBusy(repo.id);
    setError(null);
    try {
      await api.delete(`/api/repos/${encodeURIComponent(repo.id)}`);
      repos.setData((current) => (current ? { repos: current.repos.filter((r) => r.id !== repo.id) } : current));
      reposChanged();
      if (checked?.id === repo.id) setChecked(null);
    } catch (err) {
      setError(errorText(err));
      repos.reload();
    } finally {
      setBusy(null);
    }
  };

  return (
    <main>
      <div className="page-head">
        <h1>레포 관리</h1>
        <button type="button" className="btn btn-primary" onClick={() => setAdding(true)}>
          + 레포 추가
        </button>
      </div>
      <p className="muted small">
        흐름을 돌릴 GitHub 레포입니다. 레포를 누르면 그 레포의 이슈와 이슈별 진행 상태를 보고 바로 실행합니다. 실행 창·설계·트리거의 레포 칸에서 고릅니다. 로컬 폴더는 origin·브랜치·아직 push하지 않은 검사 설정을 읽기만 하고,
        실행은 언제나 GitHub에서 새로 가져온 작업 폴더에서 합니다.
      </p>
      {notice && <Notice tone="ok">{notice}</Notice>}
      {error && <Notice tone="bad">{error}</Notice>}
      <ErrorBox error={repos.error} onRetry={repos.reload} />
      {repos.loading && !repos.data && <p className="muted">불러오는 중…</p>}
      {repos.data && list.length === 0 && <p className="muted">등록한 레포가 없습니다. 레포 추가로 시작하세요.</p>}
      {list.length > 0 && (
        <table className="table" data-testid="repo-table">
          <thead>
            <tr>
              <th>레포</th>
              <th>로컬 폴더</th>
              <th>마지막 점검</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {list.map((repo) => {
              const last = lastCheckText(repo);
              return (
                <tr key={repo.id} data-repo={repo.repo}>
                  <td>
                    <Link href={`/repos/detail/?id=${encodeURIComponent(repo.id)}`} className="repo-link">
                      <strong>{repo.repo}</strong>
                    </Link>
                    {repo.title !== repo.repo && <div className="muted small">{repo.title}</div>}
                  </td>
                  <td className="small">{repo.localPath ? <code>{repo.localPath}</code> : <span className="muted">없음</span>}</td>
                  <td>
                    <span className={`badge ${last.tone}`}>{last.text}</span>
                    {repo.appChecks && (
                      <span className="badge tone-info" title="앱에 저장한 검사 설정이 있습니다">
                        앱 검사 설정
                      </span>
                    )}
                    {repo.lastCheckedAt && <div className="muted small">{formatTime(repo.lastCheckedAt)}</div>}
                  </td>
                  <td className="row end">
                    <Link href={`/repos/detail/?id=${encodeURIComponent(repo.id)}`} className="btn btn-small btn-primary">
                      이슈
                    </Link>
                    <button type="button" className="btn btn-small" onClick={() => void check(repo)} disabled={busy !== null}>
                      {busy === repo.id ? "점검 중…" : "점검"}
                    </button>
                    <button type="button" className="btn btn-small" data-testid="checks-config-open" onClick={() => setConfiguring(repo.id)} disabled={busy !== null}>
                      검사 설정
                    </button>
                    <button type="button" className="btn btn-small btn-danger" onClick={() => void remove(repo)} disabled={busy !== null}>
                      지우기
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {checked && list.some((r) => r.id === checked.id) && (
        <section className="card" aria-label="점검 결과">
          <RepoCheckList result={checked.result} />
        </section>
      )}
      {configRepo && (
        <ChecksConfigDialog
          repo={configRepo}
          onClose={() => setConfiguring(null)}
          onSaved={(message) => {
            setConfiguring(null);
            setNotice(message);
            reposChanged();
            void check(configRepo); // 점검 결과(검사 설정 줄)를 바로 맞춘다
          }}
        />
      )}
      {adding && (
        <RepoAddDialog
          onClose={() => setAdding(false)}
          onSaved={(repo, created) => {
            setAdding(false);
            setNotice(created ? `${repo.repo}를 등록했습니다.` : `이미 있던 ${repo.repo}를 바꿨습니다.`);
            repos.reload();
            reposChanged();
          }}
        />
      )}
    </main>
  );
}

type AddTab = "folder" | "name";

/** 레포 추가 창: 로컬 폴더(서버가 보여 주는 폴더 고르기 + 경로 직접 입력) 또는 owner/name. */
export function RepoAddDialog({ onClose, onSaved }: { onClose: () => void; onSaved: (repo: Repo, created: boolean) => void }) {
  const [tab, setTab] = useState<AddTab>("folder");
  const tabs: { key: AddTab; label: string }[] = [
    { key: "folder", label: "내 컴퓨터의 폴더" },
    { key: "name", label: "owner/name" },
  ];
  return (
    <div className="dialog-backdrop" role="presentation" onClick={onClose}>
      <div
        className="dialog dialog-wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="repo-add-title"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
        }}
      >
        <div className="row">
          <h2 id="repo-add-title">레포 추가</h2>
          <span className="spacer" />
          <button type="button" className="btn btn-small" onClick={onClose}>
            닫기
          </button>
        </div>
        <div className="tabs" role="tablist" aria-label="등록하는 길">
          {tabs.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              id={`repo-tab-${t.key}`}
              aria-selected={tab === t.key}
              aria-controls={`repo-panel-${t.key}`}
              className={tab === t.key ? "tab active" : "tab"}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div role="tabpanel" id={`repo-panel-${tab}`} aria-labelledby={`repo-tab-${tab}`} className="tab-panel">
          {tab === "folder" ? <FolderTab onSaved={onSaved} /> : <NameTab onSaved={onSaved} />}
        </div>
      </div>
    </div>
  );
}

function useSave(onSaved: (repo: Repo, created: boolean) => void) {
  const api = useApi();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async (body: { repo?: string; path?: string; title?: string }) => {
    setBusy(true);
    setError(null);
    try {
      const saved = await api.post<Repo & { created: boolean }>("/api/repos", body);
      onSaved(saved, saved.created);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, save };
}

function NameTab({ onSaved }: { onSaved: (repo: Repo, created: boolean) => void }) {
  const [repo, setRepo] = useState("");
  const [title, setTitle] = useState("");
  const { busy, error, save } = useSave(onSaved);
  const ok = validRepo(repo.trim());
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (ok) void save({ repo: repo.trim(), ...(title.trim() ? { title: title.trim() } : {}) });
  };
  return (
    <form onSubmit={submit} noValidate>
      <div className="field">
        <label htmlFor="repo-add-name">레포</label>
        <input id="repo-add-name" placeholder="owner/name" value={repo} maxLength={200} autoComplete="off" spellCheck={false} onChange={(e) => setRepo(e.target.value)} />
        {repo.trim() && !ok && <p className="field-error">owner/name 모양이어야 합니다</p>}
      </div>
      <div className="field">
        <label htmlFor="repo-add-title-input">보일 이름(선택)</label>
        <input id="repo-add-title-input" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="row end">
        <button type="submit" className="btn btn-primary" disabled={busy || !ok}>
          {busy ? "등록하는 중…" : "등록"}
        </button>
      </div>
    </form>
  );
}

function FolderTab({ onSaved }: { onSaved: (repo: Repo, created: boolean) => void }) {
  const api = useApi();
  const [browse, setBrowse] = useState<string | null>(null);
  const folders = useLoad<FolderListing>(`folders:${browse ?? ""}`, () =>
    api.get<FolderListing>(browse ? `/api/fs/folders?path=${encodeURIComponent(browse)}` : "/api/fs/folders"),
  );
  const [path, setPath] = useState("");
  const [found, setFound] = useState<RepoInspect | null>(null);
  const [inspectError, setInspectError] = useState<string | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const { busy, error, save } = useSave(onSaved);
  const listing = folders.data;
  const home = listing?.home;

  const inspect = async (target: string) => {
    setPath(target);
    setFound(null);
    setInspectError(null);
    setInspecting(true);
    try {
      setFound(await api.post<RepoInspect>("/api/repos/inspect", { path: target }));
    } catch (err) {
      setInspectError(errorText(err));
    } finally {
      setInspecting(false);
    }
  };

  return (
    <div>
      <p className="muted small">홈 폴더 아래의 git 레포 폴더를 고르세요. 서버는 그 폴더의 `.git` 설정 파일에서 origin을 읽기만 합니다.</p>
      <ErrorBox error={folders.error} onRetry={folders.reload} />
      {listing && (
        <div className="folder-picker" data-testid="folder-picker">
          <div className="row">
            <code data-testid="folder-current">{shortPath(listing.path, home)}</code>
            <span className="spacer" />
            {listing.parent && (
              <button type="button" className="btn btn-small" onClick={() => setBrowse(listing.parent)}>
                ↑ 위로
              </button>
            )}
            {listing.isRepo && (
              <button type="button" className="btn btn-small" onClick={() => void inspect(listing.path)}>
                이 폴더 고르기
              </button>
            )}
          </div>
          {listing.folders.length === 0 ? (
            <p className="muted small">하위 폴더가 없습니다.</p>
          ) : (
            <ul className="folder-list">
              {listing.folders.map((folder) => (
                <li key={folder.path} data-folder={folder.name}>
                  <button type="button" className="folder-open" onClick={() => setBrowse(folder.path)}>
                    📁 {folder.name}
                  </button>
                  {folder.isRepo && (
                    <>
                      <span className="badge tone-info">git</span>
                      <button type="button" className="btn btn-small" onClick={() => void inspect(folder.path)}>
                        고르기
                      </button>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
          {listing.truncated && <p className="muted small">폴더가 많아 앞의 500개만 보입니다. 경로를 직접 넣으세요.</p>}
        </div>
      )}
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          if (path.trim()) void inspect(path.trim());
        }}
      >
        <input
          aria-label="폴더 경로"
          placeholder="~/code/my-repo"
          value={path}
          maxLength={4096}
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => {
            setPath(e.target.value);
            setFound(null);
          }}
        />
        <button type="submit" className="btn" disabled={inspecting || !path.trim()}>
          {inspecting ? "읽는 중…" : "확인"}
        </button>
      </form>
      {inspectError && <Notice tone="bad">{inspectError}</Notice>}
      {found && (
        <div className="card" data-testid="repo-inspect">
          <p>
            <strong>{found.repo}</strong> <span className="muted">· {found.branch ? `지금 브랜치 ${found.branch}` : "브랜치 없음(커밋에 바로)"}</span>
          </p>
          <p className="muted small">
            <code>{shortPath(found.path, home)}</code>
          </p>
          {error && <Notice tone="bad">{error}</Notice>}
          <div className="row end">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void save({ path: found.path })}>
              {busy ? "등록하는 중…" : "이 레포 등록"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
