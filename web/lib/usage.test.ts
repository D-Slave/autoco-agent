import { describe, expect, it } from "vitest";
import { isPeriod, periodStart } from "@/components/RunList";
import { browserZone, dayLabel, usageDays, usageFrom } from "@/components/UsageView";
import { formatCost, formatMs, formatTokens, sumUsage, totalTokens } from "@/lib/format";

describe("실행 합계 표시(P2 설계 2장)", () => {
  it("비용은 추정값: 일부 단계가 비용을 안 알려 주면 + 를 붙이고, 하나도 없으면 알 수 없음", () => {
    expect(formatCost(0.4123)).toBe("$0.41");
    expect(formatCost(0.004)).toBe("<$0.01");
    expect(formatCost(0)).toBe("$0.00");
    expect(formatCost(1.5, false)).toBe("$1.50+");
    expect(formatCost(null, false)).toBe("알 수 없음");
    expect(formatCost(null)).toBe("-");
  });

  it("토큰·시간을 짧게 적는다", () => {
    expect(formatTokens(950)).toBe("950");
    expect(formatTokens(9999)).toBe("9,999");
    expect(formatTokens(12_400)).toBe("12K");
    expect(formatTokens(3_250_000)).toBe("3.3M");
    expect(formatMs(812_000)).toBe("13분 32초");
    expect(formatMs(null)).toBe("-");
    expect(totalTokens({ inputTokens: 3, outputTokens: 4 })).toBe(7);
    expect(totalTokens(null)).toBe(0);
  });

  it("단계 usage 합은 서버와 같은 규칙(모델 단계 없으면 null, Codex가 섞이면 costComplete=false)", () => {
    expect(sumUsage([null, undefined])).toBeNull();
    const claude = { inputTokens: 100, outputTokens: 20, cacheReadInputTokens: 1000, cacheCreationInputTokens: 5, costUsd: 0.25 };
    const codex = { inputTokens: 50, outputTokens: 10, cacheReadInputTokens: 0, cacheCreationInputTokens: 0, costUsd: null };
    expect(sumUsage([claude, null, codex, claude])).toEqual({
      inputTokens: 250,
      outputTokens: 50,
      cacheReadInputTokens: 2000,
      cacheCreationInputTokens: 10,
      costUsd: 0.5,
      costComplete: false,
      modelSteps: 3,
      partialSteps: 0,
    });
    expect(sumUsage([claude])?.costComplete).toBe(true);
    expect(sumUsage([{ ...codex, partial: true }, claude])?.partialSteps).toBe(1);
  });
});

describe("기간", () => {
  const now = new Date("2026-12-08T15:30:00Z");

  it("실행 목록 기간: 7일·30일은 지금부터 거꾸로, 모르는 값은 무시", () => {
    expect(periodStart("7d", now)).toBe("2026-12-01T15:30:00.000Z");
    expect(periodStart("30d", now)).toBe("2026-11-08T15:30:00.000Z");
    expect(new Date(periodStart("today", now)).getHours()).toBe(0);
    expect(isPeriod("7d")).toBe(true);
    expect(isPeriod("toString")).toBe(false);
    expect(isPeriod(null)).toBe(false);
  });

  it("사용량 기간: 이 컴퓨터의 오늘을 넣어 N일(그날 0시부터), 날짜 칸은 서버가 준 날짜", () => {
    const from = new Date(usageFrom(7, now));
    expect([from.getHours(), from.getMinutes()]).toEqual([0, 0]);
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    expect(Math.round((today.getTime() - from.getTime()) / 86_400_000)).toBe(6);
    expect(usageFrom(30, now).endsWith("Z")).toBe(true);
    expect(dayLabel("2026-12-08")).toBe("12/8");
    expect(browserZone()).toMatch(/\S/);
    expect(usageDays("90")).toBe(90);
    expect(usageDays("12")).toBe(30);
    expect(usageDays(null)).toBe(30);
    expect(dayLabel("2026-12-08T00:00:00Z")).toBe("12/8");
  });
});
