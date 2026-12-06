import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { StepError } from "@/components/RunDetailView";

afterEach(cleanup);

describe("StepError", () => {
  it("CLAUDE_TOO_OLD: 제목·코드·서버 문구·안내", () => {
    render(<StepError code="CLAUDE_TOO_OLD" message="claude CLI가 너무 오래됐습니다: 2.1.100" />);
    const box = screen.getByTestId("step-error");
    expect(box.textContent).toContain("Claude Code 버전이 낮음");
    expect(box.textContent).toContain("CLAUDE_TOO_OLD");
    expect(box.textContent).toContain("2.1.100");
    expect(box.textContent).toContain("claude update");
  });

  it("INTERNAL: 문구가 없어도 한국어 제목과 안내를 보인다", () => {
    render(<StepError code="INTERNAL" message={null} />);
    const box = screen.getByTestId("step-error");
    expect(box.textContent).toContain("서버 내부 오류");
    expect(box.textContent).toContain("서버 로그");
  });

  it("서버 문구는 텍스트로만(HTML로 넣지 않음)", () => {
    render(<StepError code="NODE_FAILED" message="<img src=x onerror=alert(1)>" />);
    const box = screen.getByTestId("step-error");
    expect(box.querySelector("img")).toBeNull();
    expect(box.textContent).toContain("<img src=x onerror=alert(1)>");
  });
});
