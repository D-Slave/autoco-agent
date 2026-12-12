"use client";

import { useState, type FormEvent } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox, Notice } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { errorText } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import type { RepoCheckKey, RepoCheckResult, SetupItem, SetupReport } from "@/lib/types";

export const STATUS_LABELS: Record<SetupItem["status"], { text: string; tone: string }> = {
  ok: { text: "완료", tone: "tone-ok" },
  action: { text: "할 일", tone: "tone-bad" },
  optional: { text: "선택", tone: "tone-muted" },
};

export const REPO_CHECK_LABELS: Record<RepoCheckKey, string> = {
  exists: "레포가 있고 읽을 수 있음",
  push: "push 권한(쓰기 이상)",
  defaultBranch: "기본 브랜치",
  checksConfig: "검사 설정 파일(.autoco-agent.yml)",
  label: "라벨 트리거의 라벨",
  localChecksConfig: "로컬 .autoco-agent.yml(push 전 미리 보기)",
};

const CONFIG_CODES: Record<string, string> = {
  CHECKS_NOT_CONFIGURED: "기본 브랜치에 없습니다. 구현·검사가 있는 흐름(예제 v2)에 필요합니다",
  CHECKS_CONFIG_INVALID: "형식에 맞지 않습니다",
};

/** 남은 할 일 수(`action`만 센다. `optional`은 하지 않아도 된다). */
export function pendingCount(report: SetupReport | null | undefined): number {
  return report ? report.items.filter((item) => item.status === "action").length : 0;
}

/** 점검 칸의 덧붙임 글. 검사 설정은 오류 코드를 사람이 읽을 글로 바꾼다(`CODE: 파서 글`). */
export function repoCheckDetail(key: RepoCheckKey, detail: string | null): string | null {
  if (!detail) return null;
  if (key !== "checksConfig") return detail;
  const [code, ...rest] = detail.split(": ");
  const known = CONFIG_CODES[code];
  if (!known) return detail;
  const extra = rest.join(": ");
  return extra ? `${known}: ${extra}` : known;
}

function mark(passed: boolean | null): { text: string; tone: string } {
  if (passed === true) return { text: "통과", tone: "tone-ok" };
  if (passed === false) return { text: "안 됨", tone: "tone-bad" };
  return { text: "보지 않음", tone: "tone-muted" };
}

function CopyCommand({ command }: { command: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="setup-fix">
      <pre className="small" data-testid="setup-fix">
        {command}
      </pre>
      <button type="button" className="btn btn-small" onClick={() => void copy()}>
        {copied ? "복사했습니다" : "복사"}
      </button>
    </div>
  );
}

function RepoCheck({ onPassed }: { onPassed: () => void }) {
  const api = useApi();
  const [repo, setRepo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<RepoCheckResult | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const next = await api.post<RepoCheckResult>("/api/setup/repo-check", { repo: repo.trim() });
      setResult(next);
      if (next.passed) onPassed();
    } catch (err) {
      setResult(null);
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div data-testid="repo-check">
      <form className="row" onSubmit={(e) => void submit(e)}>
        <input
          aria-label="점검할 레포"
          placeholder="owner/name"
          value={repo}
          maxLength={200}
          onChange={(e) => setRepo(e.target.value)}
        />
        <button type="submit" className="btn" disabled={busy || !repo.trim()}>
          {busy ? "점검 중…" : "점검"}
        </button>
      </form>
      <p className="muted small">gh로 GitHub API만 읽습니다(복제하지 않음). 통과한 레포 이름만 기억합니다.</p>
      {error && <Notice tone="bad">{error}</Notice>}
      {result && (
        <div data-testid="repo-check-result" data-passed={String(result.passed)}>
          <p>
            <strong>{result.repo}</strong>{" "}
            <span className={`badge ${result.passed ? "tone-ok" : "tone-bad"}`}>{result.passed ? "쓸 수 있음" : "고칠 것이 있음"}</span>
          </p>
          <ul className="setup-checks">
            {result.checks.map((check) => {
              const state = mark(check.passed);
              const detail = repoCheckDetail(check.key, check.detail);
              return (
                <li key={check.key} data-check={check.key} data-passed={String(check.passed)}>
                  <span className={`badge ${state.tone}`}>{state.text}</span> {REPO_CHECK_LABELS[check.key] ?? check.key}
                  {detail && <span className="muted"> · {detail}</span>}
                </li>
              );
            })}
          </ul>
          {result.setupHosts.length > 0 && (
            <p className="small">
              setup 단계가 쓰는 네트워크 호스트: {result.setupHosts.map((host) => <code key={host}>{host} </code>)}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function ItemExtra({ item, onRepoPassed }: { item: SetupItem; onRepoPassed: () => void }) {
  if (item.key === "repoCheck") return <RepoCheck onPassed={onRepoPassed} />;
  if (item.key === "notifications") {
    return (
      <p className="small">
        <GuardedLink href="/notifications/">알림 설정 열기</GuardedLink>
      </p>
    );
  }
  if (item.key === "sandbox" && item.status !== "ok") {
    return (
      <p className="small">
        자세한 시험 결과는 <GuardedLink href="/environment/">환경 점검</GuardedLink>에 있습니다.
      </p>
    );
  }
  return null;
}

export function SetupView() {
  const api = useApi();
  const loaded = useLoad("setup", () => api.get<SetupReport>("/api/setup"));
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const refresh = async () => {
    setRefreshing(true);
    setError(null);
    try {
      const next = await api.get<SetupReport>("/api/setup?refresh=1");
      loaded.setData(() => next);
    } catch (err) {
      setError(err);
    } finally {
      setRefreshing(false);
    }
  };

  const data = loaded.data;
  return (
    <main>
      <div className="page-head">
        <h1>시작하기</h1>
        <button type="button" className="btn" disabled={refreshing} onClick={() => void refresh()}>
          {refreshing ? "점검 중…" : "다시 점검"}
        </button>
      </div>
      <p className="muted">
        처음 쓰는 순서대로 점검합니다. 명령은 화면이 실행하지 않습니다. 복사해서 터미널에서 실행한 뒤 &lsquo;다시 점검&rsquo;을 누르세요.
      </p>
      <ErrorBox error={loaded.error} onRetry={loaded.reload} />
      <ErrorBox error={error} />
      {loaded.loading && !data && <p className="muted">점검하는 중…</p>}
      {data?.done && <Notice tone="ok">준비가 끝났습니다. 흐름 화면에서 예제 흐름을 실행해 보세요.</Notice>}
      {data && (
        <ol className="setup-list" data-testid="setup-list">
          {data.items.map((item) => {
            const label = STATUS_LABELS[item.status];
            return (
              <li key={item.key} className="card" data-key={item.key} data-status={item.status}>
                <h2>
                  {item.title} <span className={`badge ${label.tone}`}>{label.text}</span>
                </h2>
                {item.detail && <p className="small">{item.detail}</p>}
                {item.fix && item.status !== "ok" && <CopyCommand command={item.fix} />}
                <ItemExtra item={item} onRepoPassed={loaded.reload} />
              </li>
            );
          })}
        </ol>
      )}
    </main>
  );
}

/** 첫 화면의 시작하기 띠: 남은 할 일이 있을 때만. */
export function SetupBanner() {
  const api = useApi();
  const loaded = useLoad("setup", () => api.get<SetupReport>("/api/setup"));
  const count = pendingCount(loaded.data);
  if (!loaded.data || loaded.data.done || count === 0) return null;
  return (
    <div className="setup-banner" data-testid="setup-banner">
      <span>
        시작하기: 남은 할 일 <strong>{count}</strong>개
      </span>
      <GuardedLink href="/setup/" className="btn btn-small">
        시작하기 열기
      </GuardedLink>
    </div>
  );
}
