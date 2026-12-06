import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SkillPicker } from "@/components/SkillPicker";
import { BUILTIN, makeSkill, skillId } from "@/test/fixtures";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

afterEach(cleanup);

const A = makeSkill({ name: "API 점검", totalSize: 2048 });
const B = makeSkill({ name: "문서 규칙", sourceKind: "GITHUB", license: null, source: { repo: "o/r", commitSha: "1234567890abc" } });
const OFF = makeSkill({ name: "꺼진 것", enabled: false });
const SKILLS = [BUILTIN, A, B, OFF];

function chosenNames() {
  const list = screen.getByRole("list", { name: /고른 스킬/ });
  return within(list)
    .getAllByRole("listitem")
    .map((li) => li.querySelector(".skill-name")?.textContent);
}

describe("SkillPicker", () => {
  it("내장은 늘 맨 앞에 뺄 수 없게, 고른 순서대로 보인다", () => {
    render(<SkillPicker skills={SKILLS} value={[B.id, A.id]} onChange={() => {}} stage="design" idPrefix="t" />);
    expect(chosenNames()).toEqual(["기본 설계", "문서 규칙", "API 점검"]);
    const builtinRow = document.querySelector('[data-builtin="true"]') as HTMLElement;
    expect(within(builtinRow).queryByRole("button")).toBeNull();
    expect(within(builtinRow).getByText(/늘 들어감/)).toBeTruthy();
  });

  it("위·아래·빼기·더하기가 순서 있는 id 목록을 낸다", () => {
    const onChange = vi.fn();
    render(<SkillPicker skills={SKILLS} value={[B.id, A.id]} onChange={onChange} stage="design" idPrefix="t" />);
    fireEvent.click(screen.getByRole("button", { name: "API 점검 위로" }));
    expect(onChange).toHaveBeenLastCalledWith([A.id, B.id]);
    fireEvent.click(screen.getByRole("button", { name: "문서 규칙 빼기" }));
    expect(onChange).toHaveBeenLastCalledWith([A.id]);
    expect((screen.getByRole("button", { name: "문서 규칙 위로" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "API 점검 아래로" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("꺼진 스킬·내장은 더할 목록에 없고, 꺼진 걸 골라 두었으면 쓸 수 없다고 보인다", () => {
    const onChange = vi.fn();
    render(<SkillPicker skills={SKILLS} value={[OFF.id]} onChange={onChange} stage="design" idPrefix="t" />);
    expect(screen.queryByRole("button", { name: "꺼진 것 더하기" })).toBeNull();
    expect(screen.queryByRole("button", { name: "기본 설계 더하기" })).toBeNull();
    expect(screen.getByText("지워졌거나 꺼짐")).toBeTruthy();
    expect(screen.getByText(/쓸 수 없는 스킬 1개/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "API 점검 더하기" }));
    expect(onChange).toHaveBeenLastCalledWith([OFF.id, A.id]);
  });

  it("상한에 닿으면 더하기를 막고, 합계 크기·라이선스·외부 스킬 안내를 보인다", () => {
    render(<SkillPicker skills={SKILLS} value={[B.id]} onChange={() => {}} stage="design" maxItems={1} idPrefix="t" />);
    expect((screen.getByRole("button", { name: "API 점검 더하기" }) as HTMLButtonElement).disabled).toBe(true);
    const summary = screen.getByTestId("skill-summary");
    expect(summary.textContent).toContain("추가 스킬 1개");
    expect(summary.textContent).toContain("라이선스 없음: 문서 규칙");
    expect(summary.textContent).toContain("모델 지시문");
  });

  it("스킬 이름은 글로만 그린다", () => {
    const evil = makeSkill({ name: "<img src=x onerror=alert(1)>", id: skillId(77) });
    render(<SkillPicker skills={[evil]} value={[evil.id]} onChange={() => {}} stage="design" idPrefix="t" />);
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getAllByText("<img src=x onerror=alert(1)>").length).toBeGreaterThan(0);
  });
});
