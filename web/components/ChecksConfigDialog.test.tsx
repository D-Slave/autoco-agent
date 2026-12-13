// 검사 설정 창: 저장한 게 없으면 초안을 채우고, 형식 오류는 서버 이유와 함께, 저장하면 알린다. 이슈 화면 경고 조건.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CHECKS_TEMPLATE, ChecksConfigDialog, missingChecks } from "@/components/ChecksConfigDialog";
import type { Repo } from "@/lib/types";
import { fakeApi } from "@/test/fakeApi";

afterEach(cleanup);

const REPO: Repo = {
  id: "a".repeat(32),
  repo: "D-Slave/dasibom",
  title: "D-Slave/dasibom",
  localPath: null,
  createdAt: "2026-12-13T00:00:00Z",
  lastCheckedAt: "2026-12-13T00:00:00Z",
  lastPassed: false,
  lastCheck: {
    repo: "D-Slave/dasibom",
    passed: false,
    setupHosts: [],
    checks: [{ key: "checksConfig", passed: false, detail: "CHECKS_NOT_CONFIGURED" }],
  },
};
const PATH = `/api/repos/${REPO.id}/checks-config`;
const SUGGESTION = "version: 1\nchecks:\n  - name: lint\n    run: pnpm run lint\n";

describe("검사 설정 창", () => {
  it("저장한 게 없으면 초안, 형식 오류는 이유와 함께, 저장하면 알린다", async () => {
    const onSaved = vi.fn();
    let attempt = 0;
    const { wrapper, calls } = fakeApi({
      [`GET ${PATH}`]: { repo: REPO.repo, file: ".autoco-agent.yml", text: null, suggestion: SUGGESTION },
      [`PUT ${PATH}`]: () =>
        ++attempt === 1
          ? { status: 400, body: { error: { code: "CHECKS_CONFIG_INVALID", message: "검사 설정 형식이 맞지 않습니다", detail: "checks: 비어 있음" } } }
          : { summary: "setup 0개, checks 1개" },
    });
    render(<ChecksConfigDialog repo={REPO} onClose={vi.fn()} onSaved={onSaved} />, { wrapper });
    const input = (await screen.findByLabelText("검사 설정")) as HTMLTextAreaElement;
    expect(input.value).toBe(SUGGESTION);
    expect(screen.getByText(/package.json의 스크립트로 초안/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "지우기" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByText("검사 설정 형식이 맞지 않습니다: checks: 비어 있음")).toBeTruthy();
    expect(onSaved).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: SUGGESTION + "# 고침\n" } });
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith("D-Slave/dasibom 검사 설정을 저장했습니다(setup 0개, checks 1개)."));
    expect(calls.filter((c) => c.method === "PUT").at(-1)?.body).toEqual({ text: SUGGESTION + "# 고침\n" });
  });

  it("초안이 없으면 빈 틀, 저장한 게 있으면 그 글과 지우기", async () => {
    const { wrapper } = fakeApi({ [`GET ${PATH}`]: { repo: REPO.repo, file: ".autoco-agent.yml", text: null, suggestion: null } });
    render(<ChecksConfigDialog repo={REPO} onClose={vi.fn()} onSaved={vi.fn()} />, { wrapper });
    expect(((await screen.findByLabelText("검사 설정")) as HTMLTextAreaElement).value).toBe(CHECKS_TEMPLATE);
    cleanup();
    const saved = fakeApi({ [`GET ${PATH}`]: { repo: REPO.repo, file: ".autoco-agent.yml", text: SUGGESTION, suggestion: null } });
    render(<ChecksConfigDialog repo={REPO} onClose={vi.fn()} onSaved={vi.fn()} />, { wrapper: saved.wrapper });
    expect(((await screen.findByLabelText("검사 설정")) as HTMLTextAreaElement).value).toBe(SUGGESTION);
    expect(screen.getByRole("button", { name: "지우기" })).toBeTruthy();
  });
});

describe("검사 설정이 없는 레포", () => {
  it("마지막 점검이 설정 없음이고 앱 설정도 없을 때만", () => {
    expect(missingChecks(REPO)).toBe(true);
    expect(missingChecks({ ...REPO, appChecks: true })).toBe(false);
    expect(missingChecks({ ...REPO, lastCheck: null })).toBe(false);
    expect(
      missingChecks({ ...REPO, lastCheck: { ...REPO.lastCheck!, checks: [{ key: "checksConfig", passed: true, detail: "setup 1개, checks 1개" }] } }),
    ).toBe(false);
  });
});
