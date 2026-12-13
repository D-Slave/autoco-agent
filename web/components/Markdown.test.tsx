import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Markdown, parseBlocks } from "@/components/Markdown";
import { OutputValue } from "@/components/RunValues";

afterEach(cleanup);

describe("Markdown", () => {
  it("제목·목록·체크·표·코드·인용을 그린다", () => {
    const { container } = render(
      <Markdown
        text={[
          "## 목표",
          "",
          "**굵게**와 *기울임*, `code`가 있는 문단",
          "이어지는 줄",
          "",
          "- 하나",
          "  - 안쪽",
          "- 둘",
          "",
          "1. 첫째",
          "2. 둘째",
          "",
          "- [x] 끝남",
          "- [ ] 남음",
          "",
          "| 이름 | 값 |",
          "|---|---|",
          "| a | 1 |",
          "",
          "```ts",
          "const a = 1;",
          "```",
          "",
          "> 인용",
          "",
          "---",
        ].join("\n")}
      />,
    );
    expect(container.querySelector("h3")?.textContent).toBe("목표");
    expect(container.querySelector("p strong")?.textContent).toBe("굵게");
    expect(container.querySelector("p em")?.textContent).toBe("기울임");
    expect(container.querySelector("p code")?.textContent).toBe("code");
    expect(container.querySelector("p")?.textContent).toContain("문단 이어지는 줄");
    expect(container.querySelector("ul ul li")?.textContent).toBe("안쪽");
    expect(container.querySelectorAll("ol > li")).toHaveLength(2);
    expect([...container.querySelectorAll("li.md-check")].map((li) => li.textContent)).toEqual(["☑ 끝남", "☐ 남음"]);
    expect(container.querySelector("td")?.textContent).toBe("a");
    expect(container.querySelector("pre")?.textContent).toBe("const a = 1;");
    expect(container.querySelector("blockquote")?.textContent).toBe("인용");
    expect(container.querySelector("hr")).not.toBeNull();
  });

  it("HTML·링크·이미지는 글로만 보이고 요소를 만들지 않는다", () => {
    const { container } = render(
      <Markdown text={'<img src=x onerror="alert(1)"> [눌러](javascript:alert(1)) ![그림](https://x.test/a.png) <script>x</script>'} />,
    );
    expect(container.querySelector("img, a, script")).toBeNull();
    expect(container.textContent).toContain('<img src=x onerror="alert(1)">');
    expect(container.textContent).toContain("눌러");
    expect(container.textContent).not.toContain("javascript:");
    expect(container.textContent).toContain("[그림]");
  });

  it("닫히지 않은 코드 블록과 깊은 인용도 끝난다", () => {
    expect(parseBlocks("```\n열린 채")).toEqual([{ kind: "code", text: "열린 채" }]);
    expect(parseBlocks(">".repeat(50) + " 깊음").length).toBe(1);
  });
});

const SPEC = {
  title: "즐겨찾기 알림",
  markdown: "## 목표\n\n상세 내용",
  tasks: [{ key: "T1", title: "저장", description: "d", acceptanceCriteria: ["c"] }],
  runner: "claude",
};

describe("설계 보기", () => {
  it("요약이 있으면 맨 위에 보이고 태스크·상세 설계는 접힌다", () => {
    render(<OutputValue type="spec" value={{ ...SPEC, report: "## 한눈에 보기\n\n알림을 보냅니다." }} />);
    expect(screen.getByTestId("spec-report").textContent).toContain("알림을 보냅니다.");
    expect(screen.getByTestId("spec-tasks").hasAttribute("open")).toBe(false);
    expect(screen.getByTestId("spec-detail").hasAttribute("open")).toBe(false);
    expect(screen.getByTestId("spec-markdown").querySelector("h3")?.textContent).toBe("목표");
    expect(screen.queryByTestId("spec-no-report")).toBeNull();
  });

  it("요약이 없으면(예전 결과·규칙 위반) 상세 설계와 태스크를 펼쳐 보인다", () => {
    render(<OutputValue type="spec" value={{ ...SPEC, report: null }} />);
    expect(screen.getByTestId("spec-no-report").textContent).toContain("상세 설계");
    expect(screen.getByTestId("spec-tasks").hasAttribute("open")).toBe(true);
    expect(screen.getByTestId("spec-detail").hasAttribute("open")).toBe(true);
  });
});
