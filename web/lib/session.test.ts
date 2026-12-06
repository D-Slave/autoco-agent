import { describe, expect, it, vi } from "vitest";
import { bootstrapSession, keyFromHash, type SessionEnv } from "@/lib/session";

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function env(hash: string, responses: Response[]) {
  const calls: { url: string; init?: RequestInit; urlAtCall: string }[] = [];
  let currentUrl = `/flows/${hash}`;
  const replaceUrl = vi.fn((url: string) => {
    currentUrl = url;
  });
  const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init, urlAtCall: currentUrl });
    const next = responses.shift();
    if (!next) throw new Error("no response");
    return next;
  });
  const value: SessionEnv = { location: { hash, pathname: "/flows/", search: "?x=1" }, replaceUrl, fetchImpl };
  return { value, calls, replaceUrl };
}

describe("keyFromHash", () => {
  it("reads the key", () => {
    expect(keyFromHash("#key=abc")).toBe("abc");
    expect(keyFromHash("#a=1&key=xyz")).toBe("xyz");
    expect(keyFromHash("")).toBeNull();
    expect(keyFromHash("#key=")).toBeNull();
  });
});

describe("bootstrapSession", () => {
  it("strips the key from the URL before posting it", async () => {
    const e = env("#key=secret-key", [json(200, { csrfToken: "tok" })]);
    const result = await bootstrapSession(e.value);
    expect(result).toEqual({ state: "ready", csrfToken: "tok" });
    expect(e.replaceUrl).toHaveBeenCalledWith("/flows/?x=1");
    expect(e.calls).toHaveLength(1);
    expect(e.calls[0].url).toBe("/api/session");
    expect(e.calls[0].urlAtCall).toBe("/flows/?x=1");
    expect(e.calls[0].init?.method).toBe("POST");
    expect(e.calls[0].init?.credentials).toBe("same-origin");
    expect(JSON.parse(String(e.calls[0].init?.body))).toEqual({ key: "secret-key" });
  });

  it("checks the existing session without a key", async () => {
    const e = env("", [json(200, { csrfToken: "tok2" })]);
    expect(await bootstrapSession(e.value)).toEqual({ state: "ready", csrfToken: "tok2" });
    expect(e.replaceUrl).not.toHaveBeenCalled();
    expect(e.calls[0].url).toBe("/api/csrf");
    expect(e.calls[0].init?.method).toBe("GET");
  });

  it("asks to open the run.sh URL when there is no session", async () => {
    const e = env("", [json(401, { error: { code: "UNAUTHENTICATED", message: "x" } })]);
    expect(await bootstrapSession(e.value)).toEqual({ state: "no-session" });
  });

  it("reports a wrong key and rate limiting", async () => {
    const wrong = env("#key=bad", [json(401, { error: { code: "INVALID_KEY", message: "x" } })]);
    expect(await bootstrapSession(wrong.value)).toEqual({ state: "invalid-key" });
    expect(wrong.replaceUrl).toHaveBeenCalled();
    const limited = env("#key=bad", [json(429, { error: { code: "TOO_MANY_ATTEMPTS", message: "x" } })]);
    expect(await bootstrapSession(limited.value)).toEqual({ state: "too-many-attempts" });
  });

  it("handles network failure", async () => {
    const e = env("", []);
    const result = await bootstrapSession(e.value);
    expect(result.state).toBe("error");
  });
});
