import { describe, expect, it, vi } from "vitest";
import { ApiClient, ApiError, CSRF_HEADER, type FetchLike } from "@/lib/api";
import { confirmLeave, setLeaveGuard } from "@/lib/leaveGuard";

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("ApiClient", () => {
  it("sends CSRF only on writes, always same-origin", async () => {
    const fetchImpl = vi.fn<FetchLike>(async () => json(200, { ok: true }));
    const api = new ApiClient({ fetchImpl, getCsrf: () => "tok" });
    await api.get("/api/flows");
    await api.put("/api/flows/1", { name: "a" });
    await api.post("/api/runs/1/cancel");
    const [getInit, putInit, postInit] = fetchImpl.mock.calls.map((c) => c[1]);
    expect((getInit?.headers as Record<string, string>)[CSRF_HEADER]).toBeUndefined();
    expect((putInit?.headers as Record<string, string>)[CSRF_HEADER]).toBe("tok");
    expect((postInit?.headers as Record<string, string>)[CSRF_HEADER]).toBe("tok");
    expect(postInit?.body).toBe("{}");
    for (const init of [getInit, putInit, postInit]) expect(init?.credentials).toBe("same-origin");
  });

  it("parses the error shape with extra fields", async () => {
    const api = new ApiClient({
      fetchImpl: async () => json(409, { error: { code: "VERSION_CONFLICT", message: "conflict", currentVersion: 4 } }),
      getCsrf: () => "tok",
    });
    const error = await api.put("/api/flows/1", {}).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("VERSION_CONFLICT");
    expect((error as ApiError).currentVersion).toBe(4);
  });

  it("calls onUnauthenticated on 401 UNAUTHENTICATED", async () => {
    const onUnauthenticated = vi.fn();
    const api = new ApiClient({
      fetchImpl: async () => json(401, { error: { code: "UNAUTHENTICATED", message: "x" } }),
      getCsrf: () => null,
      onUnauthenticated,
    });
    await expect(api.get("/api/flows")).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthenticated).toHaveBeenCalledOnce();
  });

  it("returns undefined for 204", async () => {
    const api = new ApiClient({ fetchImpl: async () => new Response(null, { status: 204 }), getCsrf: () => "t" });
    await expect(api.delete("/api/flows/1")).resolves.toBeUndefined();
  });
});

describe("leave guard", () => {
  it("asks only when there are unsaved changes", () => {
    const ask = vi.fn(() => false);
    expect(confirmLeave(ask)).toBe(true);
    expect(ask).not.toHaveBeenCalled();
    setLeaveGuard("unsaved");
    expect(confirmLeave(ask)).toBe(false);
    expect(confirmLeave(() => true)).toBe(true);
    expect(confirmLeave(ask)).toBe(true);
  });
});
