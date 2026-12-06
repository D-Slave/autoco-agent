import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApprovalBox } from "@/components/ApprovalBox";
import { ApiProvider } from "@/components/SessionProvider";
import { ApiClient, CSRF_HEADER, type FetchLike } from "@/lib/api";
import type { Step } from "@/lib/types";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const STEP: Step = {
  id: "step1",
  nodeId: "approve",
  nodeType: "human.approval",
  typeVersion: 1,
  status: "WAITING_HUMAN",
  attempt: 1,
  errorCode: null,
  errorMessage: null,
  outputs: null,
  usage: null,
  waitMessage: "<b>설계를 읽고</b> 승인하세요",
  decision: null,
  decisionNote: null,
  startedAt: null,
  finishedAt: null,
};

function setup(response: Response) {
  const fetchImpl = vi.fn<FetchLike>(async () => response);
  const api = new ApiClient({ fetchImpl, getCsrf: () => "csrf-1" });
  const onDecided = vi.fn<(step: Step) => void>();
  const onStale = vi.fn();
  render(
    <ApiProvider api={api}>
      <ApprovalBox runId="run1" step={STEP} onDecided={onDecided} onStale={onStale} />
    </ApiProvider>,
  );
  return { fetchImpl, onDecided, onStale };
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("ApprovalBox", () => {
  it("shows the wait message as text", () => {
    setup(json(200, {}));
    expect(screen.getByText("<b>설계를 읽고</b> 승인하세요")).toBeTruthy();
    expect(document.querySelector(".wait-message b")).toBeNull();
  });

  it("approves with the note and CSRF header", async () => {
    const decided = { ...STEP, status: "SUCCEEDED", decision: "approved", decisionNote: "좋아요" };
    const { fetchImpl, onDecided } = setup(json(200, decided));
    fireEvent.change(screen.getByLabelText("메모(선택)"), { target: { value: "좋아요" } });
    fireEvent.click(screen.getByRole("button", { name: "승인" }));
    await waitFor(() => expect(onDecided).toHaveBeenCalledWith(decided));
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe("/api/runs/run1/steps/step1/approve");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("same-origin");
    expect((init?.headers as Record<string, string>)[CSRF_HEADER]).toBe("csrf-1");
    expect(JSON.parse(String(init?.body))).toEqual({ note: "좋아요" });
  });

  it("rejects after confirmation", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { fetchImpl, onDecided } = setup(json(200, { ...STEP, status: "REJECTED", decision: "rejected" }));
    fireEvent.click(screen.getByRole("button", { name: "반려" }));
    await waitFor(() => expect(onDecided).toHaveBeenCalled());
    expect(fetchImpl.mock.calls[0][0]).toBe("/api/runs/run1/steps/step1/reject");
  });

  it("does not reject when the confirmation is cancelled", () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const { fetchImpl } = setup(json(200, {}));
    fireEvent.click(screen.getByRole("button", { name: "반려" }));
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("reports a step that is no longer waiting", async () => {
    const { onStale, onDecided } = setup(
      json(409, { error: { code: "STEP_NOT_WAITING", message: "사람 대기 중인 단계가 아닙니다" } }),
    );
    fireEvent.click(screen.getByRole("button", { name: "승인" }));
    await waitFor(() => expect(onStale).toHaveBeenCalled());
    expect(onDecided).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toBe("사람 대기 중인 단계가 아닙니다");
  });

  it("blocks notes over 4000 characters", () => {
    setup(json(200, {}));
    fireEvent.change(screen.getByLabelText("메모(선택)"), { target: { value: "x".repeat(4001) } });
    expect((screen.getByRole("button", { name: "승인" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
