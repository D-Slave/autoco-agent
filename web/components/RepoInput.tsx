"use client";

import { useState, type InputHTMLAttributes } from "react";
import { GuardedLink } from "@/components/AppShell";
import { useApi } from "@/components/SessionProvider";
import { errorText } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { findRepo, shouldOfferRegister } from "@/lib/repos";
import type { Repo } from "@/lib/types";

/** 등록한 레포 목록(`needed`가 거짓이면 묻지 않는다). */
export function useRepos(needed = true) {
  const api = useApi();
  return useLoad(needed ? "repos" : null, () => api.get<{ repos: Repo[] }>("/api/repos"));
}

/**
 * 레포 고르는 칸(설계 P4 4.4): 등록한 레포 목록에서 고르거나 직접 입력. 직접 입력한 레포가 목록에 없으면
 * "등록할까요?" 한 줄을 보인다. 실행 창·설계·수동 시작의 기본 레포·라벨 트리거·시작하기가 같이 쓴다.
 */
export function RepoInput({
  id,
  value,
  onChange,
  inputProps,
  offerRegister = true,
}: {
  id: string;
  value: string;
  onChange: (next: string) => void;
  /** 입력 칸에 그대로 넘길 속성(aria·maxLength·disabled 등) */
  inputProps?: Omit<InputHTMLAttributes<HTMLInputElement>, "id" | "value" | "onChange" | "list">;
  /** 목록에 없는 레포면 "등록할까요?"를 보인다(시작하기는 점검이 통과하면 스스로 등록해 끈다) */
  offerRegister?: boolean;
}) {
  const api = useApi();
  const repos = useRepos();
  const [registering, setRegistering] = useState(false);
  const [registered, setRegistered] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const list = repos.data?.repos;
  const listId = `${id}-repos`;
  const chosen = list ? findRepo(list, value) : undefined;

  const register = async () => {
    setRegistering(true);
    setError(null);
    try {
      const saved = await api.post<Repo>("/api/repos", { repo: value.trim() });
      setRegistered(saved.repo);
      repos.reload();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setRegistering(false);
    }
  };

  return (
    <>
      <input
        {...inputProps}
        id={id}
        type="text"
        autoComplete="off"
        spellCheck={false}
        placeholder={inputProps?.placeholder ?? "owner/name"}
        list={listId}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <datalist id={listId} data-testid={listId}>
        {(list ?? []).map((repo) => (
          <option key={repo.id} value={repo.repo}>
            {repo.title !== repo.repo ? `${repo.title} · ` : ""}
            {repo.localPath ? "로컬 폴더 있음" : "GitHub"}
          </option>
        ))}
      </datalist>
      {chosen && chosen.title !== chosen.repo && <p className="muted small">{chosen.title}</p>}
      {offerRegister && shouldOfferRegister(list, value) && (
        <p className="small repo-register" data-testid={`${id}-register`}>
          등록하지 않은 레포입니다.{" "}
          <button type="button" className="btn btn-small" onClick={() => void register()} disabled={registering || inputProps?.disabled}>
            {registering ? "등록하는 중…" : "레포 목록에 등록"}
          </button>
        </p>
      )}
      {registered && findRepo(list ?? [], value)?.repo === registered && (
        <p className="small ok-text" role="status">
          {registered}를 등록했습니다. <GuardedLink href="/repos/">레포</GuardedLink>에서 로컬 폴더를 붙일 수 있습니다.
        </p>
      )}
      {error && <p className="field-error small">{error}</p>}
    </>
  );
}
