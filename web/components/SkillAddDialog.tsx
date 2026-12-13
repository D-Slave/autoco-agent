"use client";

import { useState, type ChangeEvent, type FormEvent } from "react";
import { GuardedLink } from "@/components/AppShell";
import { Notice } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { PreviewPane, SkippedList } from "@/components/SkillContent";
import { ApiError } from "@/lib/api";
import { formatTime, safeHttpsUrl } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import { pickedFrom, planUpload, readUpload, REPO_PATTERN, shortSha, skillErrorText, type UploadPlan } from "@/lib/skills";
import type {
  SkillStage,
  GithubSearchResponse,
  LocalSkillsResponse,
  MarketplaceSource,
  SaveResult,
  SkillPreview,
  SourceSkillsResponse,
} from "@/lib/types";

export type AddTab = "upload" | "local" | "github" | "marketplace";

const DEFAULT_STAGES: SkillStage[] = ["design"];

/** 공식 스킬 저장소(Anthropic). 자동으로 등록하지 않고, 마켓플레이스 탭에서 단추 하나로 등록한다 */
export const OFFICIAL_SKILLS_REPO = "anthropics/skills";

const TABS: { key: AddTab; label: string }[] = [
  { key: "upload", label: "파일 올리기" },
  { key: "local", label: "내 Claude 스킬" },
  { key: "github", label: "GitHub 검색" },
  { key: "marketplace", label: "마켓플레이스" },
];

/** 스킬 추가 창: 들여오는 길 4개. 설치는 늘 미리 보기에서 본 그 내용만 저장한다(서버가 해시를 다시 확인). */
export function SkillAddDialog({
  onClose,
  onSaved,
  initialTab = "upload",
  stages = DEFAULT_STAGES,
}: {
  onClose: () => void;
  onSaved: (result: SaveResult) => void;
  initialTab?: AddTab;
  /** 설치할 때 정할 단계. 흐름 편집의 스킬 노드에서 열면 이은 AI 작업 노드의 단계 */
  stages?: SkillStage[];
}) {
  const [tab, setTab] = useState<AddTab>(initialTab);
  return (
    <div className="dialog-backdrop" role="presentation" onClick={onClose}>
      <div
        className="dialog dialog-wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="skill-add-title"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
        }}
      >
        <div className="row">
          <h2 id="skill-add-title">스킬 추가</h2>
          <span className="spacer" />
          <button type="button" className="btn btn-small" onClick={onClose}>
            닫기
          </button>
        </div>
        <div className="tabs" role="tablist" aria-label="들여오는 길">
          {TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              id={`skill-tab-${t.key}`}
              aria-selected={tab === t.key}
              aria-controls={`skill-panel-${t.key}`}
              className={tab === t.key ? "tab active" : "tab"}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div role="tabpanel" id={`skill-panel-${tab}`} aria-labelledby={`skill-tab-${tab}`} className="tab-panel">
          {tab === "upload" && <UploadTab onSaved={onSaved} stages={stages} />}
          {tab === "local" && <LocalTab onSaved={onSaved} stages={stages} />}
          {tab === "github" && <GithubTab onSaved={onSaved} stages={stages} />}
          {tab === "marketplace" && <MarketplaceTab onSaved={onSaved} stages={stages} />}
        </div>
      </div>
    </div>
  );
}

// ── 1. 파일 올리기

function UploadTab({ onSaved, stages }: { onSaved: (result: SaveResult) => void; stages: SkillStage[] }) {
  const api = useApi();
  const [plan, setPlan] = useState<UploadPlan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const pick = (event: ChangeEvent<HTMLInputElement>) => {
    const list = event.target.files;
    setError(null);
    setPlan(list && list.length > 0 ? planUpload(pickedFrom(list)) : null);
  };

  const upload = async () => {
    if (!plan || plan.files.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const files = await readUpload(plan.files);
      const result = await api.post<SaveResult>("/api/skills/upload", { files, stages });
      onSaved({ ...result, skipped: [...plan.skipped, ...result.skipped] });
    } catch (err) {
      setError(skillErrorText(err));
      setBusy(false);
    }
  };

  const hasSkillMd = plan?.files.some((f) => f.path === "SKILL.md" || f.path.endsWith("/SKILL.md")) ?? false;

  return (
    <div data-testid="upload-tab">
      <p className="small">
        <code>SKILL.md</code> 하나와 같은 폴더의 참고 <code>.md</code> 파일을 고르세요. 마크다운 글만 받습니다(스크립트·이미지는 받지 않습니다).
      </p>
      <div className="row wrap">
        <label className="btn">
          파일 고르기
          <input type="file" multiple accept=".md,text/markdown" className="sr-only" onChange={pick} data-testid="upload-files" />
        </label>
        <label className="btn">
          폴더째 고르기
          <input
            type="file"
            multiple
            className="sr-only"
            onChange={pick}
            ref={(el) => {
              if (el) el.setAttribute("webkitdirectory", "");
            }}
            data-testid="upload-folder"
          />
        </label>
      </div>
      {plan && (
        <div className="small">
          <p>올릴 파일 {plan.files.length}개:</p>
          <ul>
            {plan.files.map((f) => (
              <li key={f.path}>
                <code>{f.path}</code>
              </li>
            ))}
          </ul>
          {!hasSkillMd && plan.files.length > 0 && <p className="field-error">SKILL.md가 없습니다.</p>}
          <SkippedList skipped={plan.skipped} />
        </div>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="row end">
        <button type="button" className="btn btn-primary" disabled={busy || !plan || plan.files.length === 0 || !hasSkillMd} onClick={() => void upload()}>
          {busy ? "올리는 중…" : "올리기"}
        </button>
      </div>
    </div>
  );
}

// ── 2. 내 Claude 스킬

function LocalTab({ onSaved, stages }: { onSaved: (result: SaveResult) => void; stages: SkillStage[] }) {
  const api = useApi();
  const local = useLoad("local-skills", () => api.get<LocalSkillsResponse>("/api/skills/local"));
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const importSkill = async (name: string) => {
    setBusy(name);
    setError(null);
    try {
      onSaved(await api.post<SaveResult>("/api/skills/local/import", { name, stages }));
    } catch (err) {
      setError(skillErrorText(err));
      setBusy(null);
    }
  };

  return (
    <div data-testid="local-tab">
      <p className="small">
        이 컴퓨터의 <code>~/.claude/skills</code>에 있는 스킬을 복사해 옵니다. 그 뒤 원본이 바뀌어도 자동으로 따라가지 않습니다(&lsquo;다시 가져오기&rsquo;).
      </p>
      {local.error ? <Notice tone="bad">{skillErrorText(local.error)}</Notice> : null}
      {local.loading && !local.data && <p className="muted">불러오는 중…</p>}
      {local.data && !local.data.available && <p className="muted">스킬 폴더가 없습니다.</p>}
      {local.data && local.data.available && local.data.skills.length === 0 && <p className="muted">스킬이 없습니다.</p>}
      {local.data && local.data.skills.length > 0 && (
        <ul className="pick-list">
          {local.data.skills.map((s) => (
            <li key={s.name} className="skill-row" data-local={s.name}>
              <div className="grow">
                <strong>{s.title || s.name}</strong> <code className="muted small">{s.name}</code>
                {s.description && <div className="muted small clamp">{s.description}</div>}
                {!s.valid && <div className="field-error small">SKILL.md 머리말이 틀려 가져올 수 없습니다</div>}
              </div>
              <button type="button" className="btn btn-small" disabled={!s.valid || busy !== null} onClick={() => void importSkill(s.name)}>
                {busy === s.name ? "가져오는 중…" : s.importedSkillId ? "다시 가져오기" : "가져오기"}
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
    </div>
  );
}

// ── 3·4 공통: 미리 보기 → 설치

interface PreviewTarget {
  repo: string;
  path: string;
  ref?: string | null;
  sourceId?: string | null;
  plugin?: string | null;
}

function PreviewInstall({
  target,
  onBack,
  onSaved,
  stages,
}: {
  target: PreviewTarget;
  onBack: () => void;
  onSaved: (result: SaveResult) => void;
  stages: SkillStage[];
}) {
  const api = useApi();
  const query = new URLSearchParams({ repo: target.repo, path: target.path });
  if (target.ref) query.set("ref", target.ref);
  const path = `/api/skills/github/preview?${query.toString()}`;
  const preview = useLoad(path, () => api.get<SkillPreview>(path));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [changed, setChanged] = useState(false);

  const install = async (p: SkillPreview) => {
    setBusy(true);
    setError(null);
    setChanged(false);
    try {
      const result = await api.post<SaveResult>("/api/skills/github/install", {
        repo: p.repo,
        path: p.path,
        commitSha: p.commitSha,
        contentHash: p.contentHash,
        stages,
        sourceId: target.sourceId ?? null,
        plugin: target.plugin ?? null,
      });
      onSaved(result);
    } catch (err) {
      setChanged(err instanceof ApiError && err.code === "SKILL_CONTENT_CHANGED");
      setError(skillErrorText(err));
      setBusy(false);
    }
  };

  return (
    <div data-testid="preview-install">
      <button type="button" className="link-button" onClick={onBack}>
        ← 목록으로
      </button>
      {preview.error ? <Notice tone="bad">{skillErrorText(preview.error)}</Notice> : null}
      {preview.loading && <p className="muted">그 시점 커밋으로 내용을 받는 중…</p>}
      {preview.data && !preview.loading && <PreviewPane preview={preview.data} />}
      {error && (
        <div className="alert alert-bad" role="alert">
          <span>{error}</span>
          {changed && (
            <button
              type="button"
              className="btn btn-small"
              onClick={() => {
                setError(null);
                setChanged(false);
                preview.reload();
              }}
            >
              다시 미리 보기
            </button>
          )}
        </div>
      )}
      <div className="row end">
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || !preview.data || preview.loading}
          onClick={() => preview.data && void install(preview.data)}
        >
          {busy ? "설치하는 중…" : preview.data?.existingSkillId ? "이 내용으로 업데이트" : "설치"}
        </button>
      </div>
    </div>
  );
}

// ── 3. GitHub 검색

function GithubTab({ onSaved, stages }: { onSaved: (result: SaveResult) => void; stages: SkillStage[] }) {
  const api = useApi();
  const [q, setQ] = useState("");
  const [result, setResult] = useState<{ q: string; data: GithubSearchResponse } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState<PreviewTarget | null>(null);

  const search = async (query: string, page: number) => {
    setBusy(true);
    setError(null);
    try {
      const params = new URLSearchParams({ q: query, page: String(page) });
      const data = await api.get<GithubSearchResponse>(`/api/skills/github/search?${params.toString()}`);
      setResult({ q: query, data });
    } catch (err) {
      setError(skillErrorText(err));
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const query = q.trim();
    if (query) void search(query, 1);
  };

  if (target) return <PreviewInstall target={target} onBack={() => setTarget(null)} onSaved={onSaved} stages={stages} />;

  return (
    <div data-testid="github-tab">
      <form className="row" onSubmit={submit}>
        <label className="sr-only" htmlFor="github-q">
          검색어
        </label>
        <input
          id="github-q"
          className="grow"
          value={q}
          maxLength={200}
          placeholder="예: api design review"
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => setQ(e.target.value)}
        />
        <button type="submit" className="btn btn-primary" disabled={busy || q.trim() === ""}>
          {busy ? "찾는 중…" : "검색"}
        </button>
      </form>
      <p className="muted small">GitHub의 SKILL.md 파일을 찾습니다(내 gh 로그인으로 GitHub API만 부릅니다). 코드 검색은 분당 호출 수가 적습니다.</p>
      {error && <Notice tone="bad">{error}</Notice>}
      {result && result.data.items.length === 0 && <p className="muted">결과가 없습니다.</p>}
      {result && result.data.items.length > 0 && (
        <>
          <p className="muted small">
            {result.data.totalCount}개 중 {result.data.page}쪽
          </p>
          <ul className="pick-list" data-testid="github-results">
            {result.data.items.map((item) => {
              const url = safeHttpsUrl(item.url);
              return (
                <li key={`${item.repo}/${item.path}`} className="skill-row" data-result={`${item.repo}/${item.path}`}>
                  <div className="grow">
                    <strong>{item.name}</strong>{" "}
                    {url ? (
                      <a href={url} target="_blank" rel="noopener noreferrer" className="small">
                        {item.repo}
                      </a>
                    ) : (
                      <span className="small">{item.repo}</span>
                    )}{" "}
                    <code className="muted small">{item.path}</code>
                    <div className="muted small">
                      {item.stars !== null && <span>★ {item.stars} · </span>}
                      {item.license ? <span>{item.license}</span> : <span className="warn-text">라이선스 없음</span>}
                      {item.pushedAt && <span> · 최근 푸시 {formatTime(item.pushedAt)}</span>}
                      {item.installedSkillId && <span> · 설치됨</span>}
                    </div>
                    {item.description && <div className="muted small clamp">{item.description}</div>}
                  </div>
                  <button type="button" className="btn btn-small" onClick={() => setTarget({ repo: item.repo, path: item.path })}>
                    미리 보기
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="row end">
            <button type="button" className="btn btn-small" disabled={busy || result.data.page <= 1} onClick={() => void search(result.q, result.data.page - 1)}>
              이전 쪽
            </button>
            <button type="button" className="btn btn-small" disabled={busy || !result.data.hasMore} onClick={() => void search(result.q, result.data.page + 1)}>
              다음 쪽
            </button>
          </div>
        </>
      )}
    </div>
  );
}

// ── 4. 마켓플레이스 레포

const PLUGIN_REASONS: Record<string, string> = {
  URL: "GitHub 밖 주소",
  NPM: "npm 패키지",
  PIP: "pip 패키지",
  ARCHIVE: "압축 파일",
  COMMAND: "명령 실행(받지 않음)",
  UNKNOWN: "모르는 형식",
  INVALID: "모양이 틀림",
  LIMIT: "다른 레포가 너무 많음",
  UNREACHABLE: "레포를 읽지 못함",
};

function MarketplaceTab({ onSaved, stages }: { onSaved: (result: SaveResult) => void; stages: SkillStage[] }) {
  const api = useApi();
  const sources = useLoad("skill-sources", () => api.get<{ sources: MarketplaceSource[] }>("/api/skill-sources"));
  const [repo, setRepo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  const add = async (event: FormEvent) => {
    event.preventDefault();
    await register(repo.trim());
  };
  const register = async (value: string) => {
    if (!REPO_PATTERN.test(value)) {
      setError("owner/repo 모양으로 넣으세요");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const source = await api.post<MarketplaceSource>("/api/skill-sources", { repo: value });
      setRepo("");
      sources.setData((current) => ({ sources: [...(current?.sources ?? []), source] }));
      setSelected(source.id);
    } catch (err) {
      setError(skillErrorText(err));
    } finally {
      setBusy(false);
    }
  };

  if (selected) {
    return (
      <SourceSkills
        id={selected}
        onBack={() => setSelected(null)}
        onRemoved={() => {
          setSelected(null);
          sources.reload();
        }}
        onSaved={onSaved}
        stages={stages}
      />
    );
  }

  const list = sources.data?.sources ?? [];
  const hasOfficial = list.some((s) => s.repo.toLowerCase() === OFFICIAL_SKILLS_REPO);
  return (
    <div data-testid="marketplace-tab">
      <form className="row" onSubmit={add}>
        <label className="sr-only" htmlFor="market-repo">
          마켓플레이스 레포
        </label>
        <input
          id="market-repo"
          className="grow"
          value={repo}
          placeholder="owner/repo"
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => setRepo(e.target.value)}
        />
        <button type="submit" className="btn btn-primary" disabled={busy || repo.trim() === ""}>
          {busy ? "읽는 중…" : "레포 추가"}
        </button>
      </form>
      {error && <Notice tone="bad">{error}</Notice>}
      {sources.error ? <Notice tone="bad">{skillErrorText(sources.error)}</Notice> : null}
      {sources.data && !hasOfficial && (
        <div className="card official-source row" data-testid="official-source">
          <div className="grow">
            <strong>공식 스킬 저장소</strong> <code className="small">{OFFICIAL_SKILLS_REPO}</code>
            <div className="muted small">Anthropic이 공개한 예시 스킬 모음(문서 다루기·스킬 만들기 등). 등록하면 목록을 읽어 옵니다.</div>
          </div>
          <button type="button" className="btn btn-primary btn-small" disabled={busy} onClick={() => void register(OFFICIAL_SKILLS_REPO)}>
            {busy ? "읽는 중…" : "등록하고 열기"}
          </button>
        </div>
      )}
      {sources.data && list.length === 0 && (
        <div className="empty small" data-testid="marketplace-empty">
          <p>등록한 마켓플레이스가 없습니다.</p>
          <p className="muted">
            Claude 플러그인 마켓플레이스 형식(<code>.claude-plugin/marketplace.json</code>)의 GitHub 레포, 또는 <code>skills/*/SKILL.md</code> 배치의
            스킬 모음 레포를 <code>owner/repo</code> 모양으로 넣으세요.
          </p>
        </div>
      )}
      {list.length > 0 && (
        <ul className="pick-list">
          {list.map((s) => (
            <li key={s.id} className="skill-row" data-source={s.id}>
              <div className="grow">
                <strong>{s.name}</strong> <span className="small">{s.repo}</span>
                <div className="muted small">
                  {s.kind === "collection" ? "스킬 모음" : `플러그인 ${s.pluginCount}개`} · 스킬 {s.skillCount}개 · 읽은 시각 {formatTime(s.fetchedAt)}
                </div>
              </div>
              <button type="button" className="btn btn-small" onClick={() => setSelected(s.id)}>
                열기
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function SourceSkills({
  id,
  onBack,
  onRemoved,
  onSaved,
  stages,
}: {
  id: string;
  onBack: () => void;
  onRemoved: () => void;
  onSaved: (result: SaveResult) => void;
  stages: SkillStage[];
}) {
  const api = useApi();
  const path = `/api/skill-sources/${encodeURIComponent(id)}/skills`;
  const data = useLoad(path, () => api.get<SourceSkillsResponse>(path));
  const [target, setTarget] = useState<PreviewTarget | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  const refresh = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.post(`/api/skill-sources/${encodeURIComponent(id)}/refresh`);
      data.reload();
    } catch (err) {
      setError(skillErrorText(err));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!window.confirm("이 마켓플레이스 등록을 지울까요? 이미 설치한 스킬은 그대로 남습니다.")) return;
    try {
      await api.delete(`/api/skill-sources/${encodeURIComponent(id)}`);
      onRemoved();
    } catch (err) {
      setError(skillErrorText(err));
    }
  };

  if (target) return <PreviewInstall target={target} onBack={() => setTarget(null)} onSaved={onSaved} stages={stages} />;

  const source = data.data?.source;
  const url = safeHttpsUrl(source?.url);
  return (
    <div data-testid="source-skills">
      <button type="button" className="link-button" onClick={onBack}>
        ← 마켓플레이스 목록
      </button>
      {data.error ? <Notice tone="bad">{skillErrorText(data.error)}</Notice> : null}
      {source && (
        <div className="row wrap">
          <h3>
            {source.name}{" "}
            {url ? (
              <a href={url} target="_blank" rel="noopener noreferrer" className="small">
                {source.repo}
              </a>
            ) : (
              <span className="small">{source.repo}</span>
            )}
          </h3>
          <span className="muted small">
            {shortSha(source.fetchedCommit)} · {formatTime(source.fetchedAt)}
          </span>
          <span className="spacer" />
          <button type="button" className="btn btn-small" disabled={busy} onClick={() => void refresh()}>
            {busy ? "읽는 중…" : "목록 새로 읽기"}
          </button>
          <button type="button" className="btn btn-small btn-danger" onClick={() => void remove()}>
            등록 지우기
          </button>
        </div>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
      {data.data && (
        <>
          {data.data.plugins.length > 0 && (
            <>
              <h4>플러그인</h4>
              <ul className="small plugin-list">
                {data.data.plugins.map((p) => (
                  <li key={p.name} data-plugin={p.name}>
                    <strong>{p.name}</strong> {p.description && <span className="muted">— {p.description}</span>}{" "}
                    {p.supported ? (
                      <span className="muted">스킬 {p.skillCount}개</span>
                    ) : (
                      <span className="badge tone-neutral">지원 안 함: {PLUGIN_REASONS[p.reason ?? ""] ?? p.reason ?? "?"}</span>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
          <div className="row">
            <h4 className="grow">스킬</h4>
            {data.data.skills.length > 0 && (
              <input
                type="search"
                className="skill-search"
                aria-label="스킬 찾기"
                placeholder="이름·플러그인으로 찾기"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                data-testid="source-skill-search"
              />
            )}
          </div>
          {data.data.skills.length === 0 ? (
            <p className="muted">설치할 수 있는 스킬이 없습니다.</p>
          ) : filterSourceSkills(data.data.skills, query).length === 0 ? (
            <p className="muted">찾는 스킬이 없습니다.</p>
          ) : (
            <ul className="pick-list">
              {filterSourceSkills(data.data.skills, query).map((s) => (
                <li key={`${s.repo}/${s.path}`} className="skill-row" data-market-skill={s.name}>
                  <div className="grow">
                    <strong>{s.name}</strong> <span className="muted small">{s.plugin}</span>
                    <div className="muted small">
                      {s.repo} <code>{s.path}</code>
                      {s.installedSkillId && <span> · 설치됨</span>}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn btn-small"
                    onClick={() => setTarget({ repo: s.repo, path: s.path, ref: s.commitSha, sourceId: id, plugin: s.plugin })}
                  >
                    미리 보기
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      <p className="muted small">
        설치한 스킬은 <GuardedLink href="/design/skills/">스킬</GuardedLink> 목록에 보입니다.
      </p>
    </div>
  );
}

/** 마켓플레이스 스킬 거르기: 이름·플러그인 이름에 낱말이 모두 들어 있는 것(대소문자 무시). */
export function filterSourceSkills<T extends { name: string; plugin: string | null }>(skills: T[], query: string): T[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return skills;
  return skills.filter((s) => {
    const text = `${s.name} ${s.plugin ?? ""}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });
}
