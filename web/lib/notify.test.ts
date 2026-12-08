import { describe, expect, it } from "vitest";
import { titleWithWaiting } from "@/components/AppShell";
import { SLACK_PROBLEMS, testErrorText } from "@/components/NotificationsView";
import { ApiError } from "@/lib/api";

describe("탭 제목의 승인 대기 수", () => {
  it("앞에 (N)을 붙이고, 0이면 뗀다(겹쳐 붙지 않는다)", () => {
    expect(titleWithWaiting("autoco-agent", 2, false)).toBe("(2) autoco-agent");
    expect(titleWithWaiting("(2) autoco-agent", 3, false)).toBe("(3) autoco-agent");
    expect(titleWithWaiting("(3) autoco-agent", 0, false)).toBe("autoco-agent");
    expect(titleWithWaiting("autoco-agent", 200, true)).toBe("(200+) autoco-agent");
    expect(titleWithWaiting("(200+) autoco-agent", 1, false)).toBe("(1) autoco-agent");
  });
});

describe("시험 보내기 오류 글", () => {
  it("Slack 미설정은 이유를, 보내기 실패는 서버가 준 짧은 글을 붙인다", () => {
    const missing = new ApiError(409, "SLACK_NOT_CONFIGURED", "Slack 웹훅 주소가 없거나 읽을 수 없습니다", { reason: "bad_permissions" });
    expect(testErrorText(missing)).toBe(`Slack 웹훅 주소가 없거나 읽을 수 없습니다: ${SLACK_PROBLEMS.bad_permissions}`);
    const failed = new ApiError(502, "NOTIFY_FAILED", "알림을 보내지 못했습니다", { channel: "slack", detail: "Slack 응답 HTTP 404" });
    expect(testErrorText(failed)).toBe("알림을 보내지 못했습니다: Slack 응답 HTTP 404");
    expect(testErrorText(new Error("x"))).toBe("알 수 없는 오류가 났습니다");
  });
});
