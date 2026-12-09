import { describe, expect, it } from "vitest";
import type { UpdateReport } from "@/lib/types";
import { safeReleaseUrl, updateBannerVisible } from "@/lib/update";

const base: UpdateReport = {
  current: "0.2.0",
  latest: "0.2.1",
  newer: true,
  url: "https://github.com/D-Slave/autoco-agent/releases/tag/v0.2.1",
  checkedAt: "2026-12-09T09:00:00+00:00",
  enabled: true,
  disabledReason: null,
  dismissed: false,
};

describe("updateBannerVisible", () => {
  it("켜져 있고 더 새 버전이 있고 닫지 않았을 때만", () => {
    expect(updateBannerVisible(base)).toBe(true);
    expect(updateBannerVisible({ ...base, dismissed: true })).toBe(false);
    expect(updateBannerVisible({ ...base, newer: false })).toBe(false);
    expect(updateBannerVisible({ ...base, enabled: false })).toBe(false);
    expect(updateBannerVisible({ ...base, latest: null, newer: null })).toBe(false);
    expect(updateBannerVisible(null)).toBe(false);
  });
});

describe("safeReleaseUrl", () => {
  it("고정 레포의 vX.Y.Z 태그 주소만 쓴다", () => {
    expect(safeReleaseUrl(base.url)).toBe(base.url);
    expect(safeReleaseUrl("https://github.com/someone/autoco-agent/releases/tag/v0.2.1")).toBeNull();
    expect(safeReleaseUrl("https://github.com/D-Slave/autoco-agent/releases/tag/v0.2.1/../x")).toBeNull();
    expect(safeReleaseUrl("javascript:alert(1)")).toBeNull();
    expect(safeReleaseUrl(null)).toBeNull();
  });
});
