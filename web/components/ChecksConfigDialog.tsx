"use client";

import { useState, type FormEvent } from "react";
import { ErrorBox, Notice } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { ApiError, errorText } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import type { ChecksConfigResponse, Repo } from "@/lib/types";

/** 초안을 만들 수 없을 때(package.json·스크립트가 없을 때) 채우는 빈 틀. */
export const CHECKS_TEMPLATE = `# 앱에 저장하는 검사 설정(형식은 레포의 .autoco-agent.yml과 같다). 레포에 그 파일이 있으면 그쪽을 쓴다.
version: 1
setup:
  - name: 의존성 설치
    run: npm ci
    timeoutMinutes: 15
    network:
      - registry.npmjs.org
checks:
  - name: 린트
    run: npm run lint
`;

/** 레포에 검사 설정이 없어 검사 실행이 멈추는지(마지막 점검 기준, 앱 설정이 있으면 아님). 점검한 적이 없으면 모름(false). */
export function missingChecks(repo: Repo): boolean {
  if (repo.appChecks) return false;
  const item = repo.lastCheck?.checks.find((c) => c.key === "checksConfig");
  return item?.passed === false && item.detail === "CHECKS_NOT_CONFIGURED";
}

export function checksHref(repoId: string): string {
  return `/repos/manage/?checks=${encodeURIComponent(repoId)}`;
}

/**
 * 검사 설정 창(설계 `docs/specs/2026-12-14-app-checks-config.md`): 레포에 커밋하지 않고 앱에 저장한다.
 * 형식은 `.autoco-agent.yml`과 같고, 저장할 때 서버가 검사한다. 레포에 그 파일이 있으면 그쪽이 먼저다.
 */
export function ChecksConfigDialog({ repo, onClose, onSaved }: { repo: Repo; onClose: () => void; onSaved: (message: string) => void }) {
  const api = useApi();
  const path = `/api/repos/${encodeURIComponent(repo.id)}/checks-config`;
  const [text, setText] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loaded = useLoad<ChecksConfigResponse>(`checks-config:${repo.id}`, async () => {
    const body = await api.get<ChecksConfigResponse>(path);
    setText((current) => current ?? body.text ?? body.suggestion ?? CHECKS_TEMPLATE);
    return body;
  });
  const saved = loaded.data?.text ?? null;

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!text?.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const body = await api.put<{ summary: string }>(path, { text });
      onSaved(`${repo.repo} 검사 설정을 저장했습니다(${body.summary}).`);
    } catch (err) {
      const detail = err instanceof ApiError && typeof err.extra.detail === "string" ? err.extra.detail : null;
      setError(detail ? `${errorText(err)}: ${detail}` : errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!window.confirm(`${repo.repo}의 앱 검사 설정을 지울까요?`)) return;
    setBusy(true);
    setError(null);
    try {
      await api.delete(path);
      onSaved(`${repo.repo} 검사 설정을 지웠습니다.`);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="dialog-backdrop" role="presentation" onClick={onClose}>
      <form
        className="dialog dialog-wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="checks-config-title"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
        }}
        onSubmit={(e) => void save(e)}
      >
        <div className="row">
          <h2 id="checks-config-title">검사 설정 — {repo.repo}</h2>
          <span className="spacer" />
          <button type="button" className="btn btn-small" onClick={onClose}>
            닫기
          </button>
        </div>
        <p className="muted small">
          흐름의 <strong>검사 실행</strong> 노드가 AI가 고친 코드에 돌릴 명령입니다. 레포에 커밋하지 않고 이 컴퓨터의 앱 데이터에 저장하며, AI는 이 설정을 바꿀 수 없습니다.
          레포 기본 브랜치에 <code>{loaded.data?.file ?? ".autoco-agent.yml"}</code>이 있으면 그 파일이 먼저입니다. 명령은 샌드박스에서 돌고, 바깥 연결은 <code>setup</code>의{" "}
          <code>network</code>에 적은 호스트만 열립니다.
        </p>
        <ErrorBox error={loaded.error} onRetry={loaded.reload} />
        {loaded.data && saved === null && (
          <Notice tone="info">
            {loaded.data.suggestion ? "저장한 설정이 없어 레포 package.json의 스크립트로 초안을 채웠습니다. 확인하고 저장하세요." : "저장한 설정이 없습니다. 틀을 고쳐 저장하세요."}
          </Notice>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
        {text !== null && (
          <textarea
            id="checks-config-text"
            aria-label="검사 설정"
            className="code-input"
            rows={16}
            spellCheck={false}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        )}
        <div className="row end">
          {saved !== null && (
            <button type="button" className="btn btn-danger" disabled={busy} onClick={() => void remove()}>
              지우기
            </button>
          )}
          <button type="submit" className="btn btn-primary" disabled={busy || !text?.trim()}>
            {busy ? "저장 중…" : "저장"}
          </button>
        </div>
      </form>
    </div>
  );
}
