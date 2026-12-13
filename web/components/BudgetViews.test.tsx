// 비용 한도 화면(설계 P5 4.5): 한도 칸·한도 창·실행 창 안내, 그리고 lib/budget의 값 바꾸기.

import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BudgetBlock, LimitsSection } from "@/components/BudgetViews";
import { RunStartDialog } from "@/components/RunStartDialog";
import { ApiError } from "@/lib/api";
import { breachText, budgetBreachOf, fromForm, limitTokens, meterLevel, toForm, type LimitsReport, type UsageLimits } from "@/lib/budget";
import type { NodeTypeIndex } from "@/lib/graph";
import type { Graph } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/",
}));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const NONE = { costUsd: null, tokens: null };
const NO_LIMITS: UsageLimits = { timezone: null, run: NONE, day: NONE, month: NONE, warnAt: 0.8 };
const WINDOW = { costUsd: 0, tokens: 0, unknownCostSteps: 0, start: "2026-12-12T15:00:00Z", end: "2026-12-13T15:00:00Z" };

function report(over: Partial<LimitsReport> = {}): LimitsReport {
  return {
    limits: NO_LIMITS,
    version: 0,
    timezone: "Asia/Seoul",
    used: { day: WINDOW, month: { ...WINDOW, start: "2026-11-30T15:00:00Z", end: "2026-12-31T15:00:00Z" } },
    exceeded: null,
    ...over,
  };
}

describe("lib/budget", () => {
  it("한도 토큰은 입력+출력+캐시 쓰기(캐시 읽기 뺌)", () => {
    expect(limitTokens({ inputTokens: 100, outputTokens: 20, cacheCreationInputTokens: 5 })).toBe(125);
    expect(limitTokens({ inputTokens: 1, outputTokens: 2 })).toBe(3);
    expect(limitTokens(null)).toBe(0);
  });

  it("막대 수준: 닿음은 used >= limit, 알림 기준은 limit × warnAt 이상", () => {
    expect(meterLevel(79, 100, 0.8)).toBe("ok");
    expect(meterLevel(80, 100, 0.8)).toBe("warn");
    expect(meterLevel(100, 100, 0.8)).toBe("over");
    expect(meterLevel(150, 100, 0.8)).toBe("over");
  });

  it("닿은 한도 글은 서버 글과 같은 모양이고, 서버 detail이 있으면 그것을 쓴다", () => {
    expect(breachText({ scope: "day", measure: "costUsd", limit: 5, used: 5.123 })).toBe("하루 비용 한도 $5.00 중 $5.12");
    expect(breachText({ scope: "run", measure: "tokens", limit: 100, used: 235 })).toBe("실행 한 번 토큰 한도 100 중 235");
    expect(breachText({ scope: "month", measure: "tokens", limit: 1, used: 2, detail: "서버 글" })).toBe("서버 글");
  });

  it("409 BUDGET_EXCEEDED에서 닿은 한도를 꺼낸다. 다른 오류는 null", () => {
    const err = new ApiError(409, "BUDGET_EXCEEDED", "막힘", {
      limit: { scope: "day", measure: "tokens", limit: 1000, used: 1200 },
      detail: "하루 토큰 한도 1,000 중 1,200",
    });
    expect(budgetBreachOf(err)).toEqual({ scope: "day", measure: "tokens", limit: 1000, used: 1200, detail: "하루 토큰 한도 1,000 중 1,200" });
    expect(budgetBreachOf(new ApiError(409, "VERSION_CONFLICT", "x"))).toBeNull();
    expect(budgetBreachOf(new Error("x"))).toBeNull();
  });

  it("한도 창 값 → PUT 본문: 빈 칸은 null, 비용은 0.01 단위, 토큰은 쉼표를 뺀 정수", () => {
    const form = toForm(NO_LIMITS);
    expect(form.warnPercent).toBe("80");
    form.run.tokens = "50,000";
    form.day.costUsd = "$5.004";
    form.month.costUsd = "100";
    form.warnPercent = "90";
    const { body, errors } = fromForm(form, 3, "Asia/Seoul");
    expect(errors).toEqual({});
    expect(body).toEqual({
      version: 3,
      timezone: "Asia/Seoul",
      run: { costUsd: null, tokens: 50000 },
      day: { costUsd: 5, tokens: null },
      month: { costUsd: 100, tokens: null },
      warnAt: 0.9,
    });
    expect(fromForm(toForm(body as UsageLimits), 3, "").body.run.tokens).toBe(50000);
  });

  it("틀린 값은 칸마다 알린다", () => {
    const form = toForm(NO_LIMITS);
    form.run.costUsd = "0";
    form.day.tokens = "1.5";
    form.month.tokens = "2000000000000";
    form.warnPercent = "40";
    const { errors } = fromForm(form, 0, "");
    expect(Object.keys(errors).sort()).toEqual(["day.tokens", "month.tokens", "run.costUsd", "warnAt"]);
  });
});

describe("사용량 화면 한도 칸", () => {
  it("한도가 없으면 안내만 보인다", async () => {
    const { wrapper } = fakeApi({ "GET /api/usage/limits": report() });
    render(<LimitsSection />, { wrapper });
    expect(await screen.findByTestId("limits-none")).toBeTruthy();
  });

  it("하루·한 달 막대: 알림 기준 넘음은 노랑, 닿음은 빨강이고 글과 아이콘이 함께 있다", async () => {
    const limits: UsageLimits = {
      timezone: "Asia/Seoul",
      run: { costUsd: null, tokens: 50000 },
      day: { costUsd: 5, tokens: 1000 },
      month: { costUsd: 100, tokens: null },
      warnAt: 0.8,
    };
    const { wrapper } = fakeApi({
      "GET /api/usage/limits": report({
        limits,
        used: { day: { ...WINDOW, costUsd: 4.2, tokens: 1200, unknownCostSteps: 2 }, month: { ...WINDOW, costUsd: 10, tokens: 1200 } },
        exceeded: { scope: "day", measure: "tokens", limit: 1000, used: 1200, detail: "하루 토큰 한도 1,000 중 1,200" },
      }),
    });
    render(<LimitsSection />, { wrapper });
    const dayCost = await screen.findByTestId("meter-day-costUsd");
    expect(dayCost.dataset.level).toBe("warn");
    expect(dayCost.textContent).toContain("알림 기준 넘음");
    expect(dayCost.textContent).toContain("$4.20 / $5.00 (84%)");
    const dayTokens = screen.getByTestId("meter-day-tokens");
    expect(dayTokens.dataset.level).toBe("over");
    expect(dayTokens.textContent).toContain("한도에 닿음");
    expect(screen.getByTestId("meter-month-costUsd").dataset.level).toBe("ok");
    expect(screen.queryByTestId("meter-month-tokens")).toBeNull();
    expect(screen.getByTestId("limits-exceeded").textContent).toContain("하루 토큰 한도 1,000 중 1,200");
    const notes = screen.getByTestId("limits-notes").textContent ?? "";
    expect(notes).toContain("실행 한 번: 토큰 50,000");
    expect(notes).toContain("Asia/Seoul");
    expect(notes).toContain("비용을 모르는 단계 2개");
  });

  it("한도 창: 저장하면 버전·시간대와 함께 PUT하고 새 값으로 바꾼다", async () => {
    const saved = report({ version: 1, limits: { ...NO_LIMITS, timezone: "Asia/Seoul", run: { costUsd: null, tokens: 50000 } } });
    const { wrapper, calls } = fakeApi({ "GET /api/usage/limits": report(), "PUT /api/usage/limits": saved });
    render(<LimitsSection />, { wrapper });
    fireEvent.click(await screen.findByTestId("limits-edit"));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByTestId("limits-subscription").textContent).toContain("토큰 한도");
    fireEvent.change(within(dialog).getByLabelText("실행 한 번 토큰"), { target: { value: "50000" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.body).toMatchObject({ version: 0, run: { costUsd: null, tokens: 50000 }, day: NONE, month: NONE, warnAt: 0.8 });
    expect(screen.getByTestId("limits-notes").textContent).toContain("토큰 50,000");
  });

  it("한도 창: 틀린 값은 보내지 않고, 버전 충돌은 다시 불러오라고 알린다", async () => {
    const { wrapper, calls } = fakeApi({
      "GET /api/usage/limits": report(),
      "PUT /api/usage/limits": { status: 409, body: { error: { code: "VERSION_CONFLICT", message: "버전 충돌" } } },
    });
    render(<LimitsSection />, { wrapper });
    fireEvent.click(await screen.findByTestId("limits-edit"));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("하루 비용($)"), { target: { value: "-1" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "저장" }));
    expect(within(dialog).getByText("0보다 큰 금액(달러)을 넣거나 비우세요")).toBeTruthy();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);

    fireEvent.change(within(dialog).getByLabelText("하루 비용($)"), { target: { value: "5" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "저장" }));
    expect(await within(dialog).findByText(/다른 창에서 한도가 바뀌었습니다/)).toBeTruthy();
  });
});

describe("실행 시작 안내", () => {
  it("하루·한 달 한도에 이미 닿았으면 이유와 한도 바꾸기 링크", async () => {
    const { wrapper } = fakeApi({
      "GET /api/usage/limits": report({ exceeded: { scope: "month", measure: "costUsd", limit: 100, used: 101, detail: "한 달 비용 한도 $100.00 중 $101.00" } }),
    });
    render(<BudgetBlock />, { wrapper });
    const block = await screen.findByTestId("budget-block");
    expect(block.textContent).toContain("한 달 비용 한도 $100.00 중 $101.00");
    expect(within(block).getByRole("link", { name: "한도 바꾸기" }).getAttribute("href")).toMatch(/^\/usage\/?#limits$/);
  });

  it("닿지 않았으면(또는 옛 서버) 아무것도 없다", async () => {
    const { wrapper, calls } = fakeApi({});
    render(<BudgetBlock />, { wrapper });
    await waitFor(() => expect(calls.length).toBe(1));
    expect(screen.queryByTestId("budget-block")).toBeNull();
  });

  it("실행 창: 서버가 409 BUDGET_EXCEEDED로 막으면 일반 오류 대신 한도 안내를 보인다", async () => {
    const { wrapper } = fakeApi({
      "GET /api/usage/limits": report(),
      "POST /api/flows/f1/runs": {
        status: 409,
        body: {
          error: {
            code: "BUDGET_EXCEEDED",
            message: "비용 한도에 닿아 실행을 시작하지 않았습니다",
            limit: { scope: "day", measure: "costUsd", limit: 5, used: 5.12 },
            detail: "하루 비용 한도 $5.00 중 $5.12",
          },
        },
      },
    });
    const graph = { nodes: [], edges: [] } as unknown as Graph;
    render(<RunStartDialog flowId="f1" flowName="흐름" graph={graph} index={{} as NodeTypeIndex} onClose={() => {}} onStarted={() => {}} />, {
      wrapper,
    });
    fireEvent.click(screen.getByRole("button", { name: "실행" }));
    const block = await screen.findByTestId("budget-block");
    expect(block.textContent).toContain("하루 비용 한도 $5.00 중 $5.12");
    expect(screen.queryByText("비용 한도에 닿아 실행을 시작하지 않았습니다")).toBeNull();
  });
});
