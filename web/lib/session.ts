// 세션 시작(계약 0.2): 주소의 #key를 바로 지우고 POST /api/session, 없으면 GET /api/csrf.

import { ApiError, isRecord, toApiError, type FetchLike } from "@/lib/api";

export type SessionResult =
  | { state: "ready"; csrfToken: string }
  | { state: "no-session" }
  | { state: "invalid-key" }
  | { state: "too-many-attempts" }
  | { state: "error"; message: string };

export interface SessionEnv {
  /** 지금 주소의 hash(`#key=...`), pathname, search */
  location: { hash: string; pathname: string; search: string };
  /** history.replaceState */
  replaceUrl: (url: string) => void;
  fetchImpl: FetchLike;
}

/** hash에서 열쇠를 꺼낸다(`#key=abc` 또는 `#a=1&key=abc`). */
export function keyFromHash(hash: string): string | null {
  const raw = hash.startsWith("#") ? hash.slice(1) : hash;
  if (raw === "") return null;
  const key = new URLSearchParams(raw).get("key");
  return key && key.trim() !== "" ? key.trim() : null;
}

function csrfOf(body: unknown): string | null {
  return isRecord(body) && typeof body.csrfToken === "string" && body.csrfToken !== "" ? body.csrfToken : null;
}

async function readCsrf(response: Response): Promise<string | null> {
  try {
    return csrfOf(await response.json());
  } catch {
    return null;
  }
}

export async function bootstrapSession(env: SessionEnv): Promise<SessionResult> {
  const key = keyFromHash(env.location.hash);
  if (env.location.hash !== "") {
    // 열쇠가 주소창·방문 기록에 남지 않게 요청보다 먼저 지운다
    env.replaceUrl(env.location.pathname + env.location.search);
  }
  try {
    if (key !== null) {
      const response = await env.fetchImpl("/api/session", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ key }),
      });
      if (response.ok) {
        const csrf = await readCsrf(response);
        return csrf ? { state: "ready", csrfToken: csrf } : { state: "error", message: "세션 응답이 올바르지 않습니다" };
      }
      const error = await toApiError(response);
      if (error.code === "INVALID_KEY") return { state: "invalid-key" };
      if (error.code === "TOO_MANY_ATTEMPTS") return { state: "too-many-attempts" };
      return { state: "error", message: error.message };
    }
    const response = await env.fetchImpl("/api/csrf", {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" },
    });
    if (response.ok) {
      const csrf = await readCsrf(response);
      return csrf ? { state: "ready", csrfToken: csrf } : { state: "error", message: "세션 응답이 올바르지 않습니다" };
    }
    const error: ApiError = await toApiError(response);
    if (error.status === 401) return { state: "no-session" };
    return { state: "error", message: error.message };
  } catch {
    return { state: "error", message: "서버에 연결하지 못했습니다. run.sh가 실행 중인지 확인하세요" };
  }
}
