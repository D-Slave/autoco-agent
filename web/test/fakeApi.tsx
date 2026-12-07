// 컴포넌트 테스트용 가짜 서버: "METHOD path" → 응답. 받은 요청은 calls에 남는다.
import type { ReactNode } from "react";
import { vi } from "vitest";
import { ApiProvider } from "@/components/SessionProvider";
import { ApiClient } from "@/lib/api";

export type Route = (body: unknown, url: string) => { status?: number; body?: unknown } | unknown;

export interface FakeCall {
  method: string;
  url: string;
  body: unknown;
}

function parseBody(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export function fakeApi(routes: Record<string, Route | unknown>) {
  const calls: FakeCall[] = [];
  const fetchImpl = vi.fn(async (input: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? parseBody(init.body) : undefined;
    calls.push({ method, url: input, body });
    const pathOnly = input.split("?")[0];
    const handler = routes[`${method} ${input}`] ?? routes[`${method} ${pathOnly}`];
    if (handler === undefined) {
      return new Response(JSON.stringify({ error: { code: "NOT_FOUND", message: `no route ${method} ${input}` } }), { status: 404 });
    }
    const result = typeof handler === "function" ? (handler as Route)(body, input) : handler;
    const shaped = result && typeof result === "object" && "status" in result ? (result as { status: number; body?: unknown }) : { status: 200, body: result };
    if (shaped.status === 204) return new Response(null, { status: 204 });
    return new Response(JSON.stringify(shaped.body ?? {}), { status: shaped.status, headers: { "Content-Type": "application/json" } });
  });
  const api = new ApiClient({ fetchImpl, getCsrf: () => "csrf" });
  const wrapper = ({ children }: { children: ReactNode }) => <ApiProvider api={api}>{children}</ApiProvider>;
  return { api, calls, wrapper };
}
