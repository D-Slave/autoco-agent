"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiClient } from "@/lib/api";
import { bootstrapSession, type SessionResult } from "@/lib/session";

type SessionState = { state: "loading" } | SessionResult | { state: "expired" };

interface SessionContextValue {
  api: ApiClient;
}

const SessionContext = createContext<SessionContextValue | null>(null);

// 개발 모드에서 effect가 두 번 돌아도 세션 요청은 한 번만(열쇠는 첫 번째에서 이미 지운다)
let bootstrapPromise: Promise<SessionResult> | null = null;

function startBootstrap(): Promise<SessionResult> {
  if (bootstrapPromise === null) {
    bootstrapPromise = bootstrapSession({
      location: window.location,
      replaceUrl: (url) => window.history.replaceState(window.history.state, "", url),
      fetchImpl: (input, init) => fetch(input, init),
    });
  }
  return bootstrapPromise;
}

export function useApi(): ApiClient {
  const value = useContext(SessionContext);
  if (value === null) throw new Error("useApi must be used inside SessionProvider");
  return value.api;
}

/** 이미 만든 ApiClient를 그대로 넘긴다(테스트용). */
export function ApiProvider({ api, children }: { api: ApiClient; children: ReactNode }) {
  const [value] = useState<SessionContextValue>(() => ({ api }));
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<SessionState>({ state: "loading" });
  // CSRF 토큰은 메모리에만 둔다(저장소에 쓰지 않는다)
  const [holder] = useState(() => {
    const csrf: { token: string | null } = { token: null };
    const api = new ApiClient({
      getCsrf: () => csrf.token,
      onUnauthenticated: () => {
        csrf.token = null;
        setSession({ state: "expired" });
      },
    });
    return { csrf, value: { api } satisfies SessionContextValue };
  });

  useEffect(() => {
    let alive = true;
    void startBootstrap().then((result) => {
      if (!alive) return;
      if (result.state === "ready") holder.csrf.token = result.csrfToken;
      setSession(result);
    });
    return () => {
      alive = false;
    };
  }, [holder]);

  const value = holder.value;

  if (session.state === "ready") {
    return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
  }
  return <SessionGate session={session} />;
}

function SessionGate({ session }: { session: Exclude<SessionState, { state: "ready" }> }) {
  if (session.state === "loading") {
    return (
      <main className="gate">
        <p className="muted">연결하는 중…</p>
      </main>
    );
  }
  let title = "run.sh가 출력한 주소로 여세요";
  let detail = "이 화면을 쓰려면 브라우저 열쇠가 필요합니다.";
  if (session.state === "invalid-key") {
    title = "열쇠가 맞지 않습니다";
    detail = "주소의 열쇠가 지금 열쇠와 다릅니다(./run.sh --reset-key로 바뀌었을 수 있습니다).";
  } else if (session.state === "too-many-attempts") {
    title = "잠시 뒤에 다시 시도하세요";
    detail = "틀린 열쇠를 너무 많이 보냈습니다. 1분 뒤에 run.sh가 출력한 주소로 다시 여세요.";
  } else if (session.state === "expired") {
    title = "세션이 끝났습니다";
    detail = "세션이 만료됐거나 열쇠가 바뀌었습니다.";
  } else if (session.state === "error") {
    title = "연결하지 못했습니다";
    detail = session.message;
  }
  return (
    <main className="gate" data-testid="session-gate" data-state={session.state}>
      <h1>autoco-agent</h1>
      <h2>{title}</h2>
      <p>{detail}</p>
      <ol>
        <li>
          터미널에서 레포 폴더로 가서 <code>./run.sh</code>를 실행합니다(이미 실행 중이면 그 터미널을 보세요).
        </li>
        <li>
          터미널에 나온 <code>http://127.0.0.1:&lt;포트&gt;/#key=…</code> 주소를 이 브라우저에서 엽니다.
        </li>
        <li>열쇠는 주소에서 바로 지워지고, 이 브라우저에 30일 동안 세션이 남습니다.</li>
      </ol>
      <p className="muted">열쇠가 든 주소는 남에게 보여 주지 마세요.</p>
    </main>
  );
}
