// AI 작업 노드 속성의 "이 노드에 붙은 스킬": 붙은 것 보이기·빼기, 그 단계에 쓸 수 있는 것만 붙이기.
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChainSkillsField } from "@/components/SkillPicker";
import { fakeApi } from "@/test/fakeApi";
import { BUILTIN, makeSkill } from "@/test/fixtures";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

afterEach(cleanup);

const A = makeSkill({ name: "API 점검", stages: ["design"] });
const B = makeSkill({ name: "문서 규칙", stages: ["design"] });
const IMPL = makeSkill({ name: "구현 규칙", stages: ["implement"] });
const OFF = makeSkill({ name: "꺼진 것", stages: ["design"], enabled: false });

function setup(attached: { skillId: string; nodeId: string }[], hasRunner = true, onAttach = vi.fn((): string | null => null), onDetach = vi.fn((): string | null => null)) {
  const { wrapper } = fakeApi({ "GET /api/skills": { skills: [BUILTIN, A, B, IMPL, OFF] } });
  render(<ChainSkillsField stage="design" attached={attached} hasRunner={hasRunner} idPrefix="t" onAttach={onAttach} onDetach={onDetach} />, { wrapper });
  return { onAttach, onDetach };
}

describe("ChainSkillsField", () => {
  it("붙은 스킬을 보이고, 빼기는 그 스킬 노드를 넘긴다", async () => {
    const { onDetach } = setup([{ skillId: A.id, nodeId: "skill" }]);
    fireEvent.click(await screen.findByRole("button", { name: "API 점검 빼기" }));
    expect(onDetach).toHaveBeenCalledWith("skill");
  });

  it("그 단계에 쓸 수 있고 아직 안 붙은 스킬만 고를 수 있다", async () => {
    const { onAttach } = setup([{ skillId: A.id, nodeId: "skill" }]);
    const select = (await screen.findByLabelText("붙일 스킬")) as HTMLSelectElement;
    expect([...select.options].map((o) => o.textContent)).toEqual(["스킬 고르기", "문서 규칙"]);
    fireEvent.change(select, { target: { value: B.id } });
    fireEvent.click(screen.getByTestId("chain-skill-attach"));
    expect(onAttach).toHaveBeenCalledWith(B.id);
  });

  it("붙이지 못한 이유를 보인다", async () => {
    setup([], true, vi.fn((): string | null => "이미 붙은 스킬입니다"));
    fireEvent.change(await screen.findByLabelText("붙일 스킬"), { target: { value: A.id } });
    fireEvent.click(screen.getByTestId("chain-skill-attach"));
    expect(screen.getByRole("alert").textContent).toBe("이미 붙은 스킬입니다");
  });

  it("실행기 입력이 없으면 붙이기 대신 안내", async () => {
    setup([], false);
    expect(await screen.findByText(/실행기 입력을 먼저 이으면/)).toBeTruthy();
    expect(screen.queryByLabelText("붙일 스킬")).toBeNull();
  });
});
