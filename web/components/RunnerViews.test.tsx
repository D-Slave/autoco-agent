// 실행기 화면(설계 P3 6장): 모델 고르기 칸, 환경 점검의 "실행기는 하나 이상".
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { ToolTable, toolProblem } from "@/components/EnvironmentView";
import { SchemaForm } from "@/components/SchemaForm";
import nodeTypes from "@/test/nodeTypesP3.json";
import { parseFormSchema } from "@/lib/schema";
import type { FormValues, ToolInfo } from "@/lib/types";

afterEach(cleanup);

const spec = nodeTypes.nodeTypes.find((t) => t.type === "runner.select")!;
const parsed = parseFormSchema(spec.paramsSchema)!;

function Form({ initial }: { initial: FormValues }) {
  const [values, setValues] = useState<FormValues>(initial);
  return (
    <>
      <SchemaForm parsed={parsed} values={values} errors={{}} onChange={setValues} idPrefix="r" />
      <output data-testid="values">{JSON.stringify(values)}</output>
    </>
  );
}

const valuesOf = () => JSON.parse(screen.getByTestId("values").textContent ?? "{}") as FormValues;

describe("모델 고르기 칸", () => {
  it("고른 실행기의 모델과 CLI 기본·직접 입력을 보이고, 실행기를 바꾸면 모델을 비운다", () => {
    render(<Form initial={{ runner: "claude", model: "" }} />);
    const model = screen.getByLabelText("모델") as HTMLSelectElement;
    expect([...model.options].map((o) => o.text)).toEqual(["CLI 기본 모델", "Opus(최신)", "Sonnet(최신)", "Haiku(최신)", "직접 입력…"]);
    fireEvent.change(model, { target: { value: "sonnet" } });
    expect(valuesOf()).toEqual({ runner: "claude", model: "sonnet" });
    fireEvent.change(screen.getByLabelText("실행기"), { target: { value: "1" } });
    expect(valuesOf()).toEqual({ runner: "codex", model: "" });
    expect([...(screen.getByLabelText("모델") as HTMLSelectElement).options].map((o) => o.text)).toEqual(["CLI 기본 모델", "직접 입력…"]);
  });

  it("직접 입력을 고르면 이름 칸이 생기고, 목록에 없는 저장값은 처음부터 직접 입력으로 보인다", () => {
    render(<Form initial={{ runner: "codex", model: "" }} />);
    expect(screen.queryByLabelText("모델 이름")).toBeNull();
    fireEvent.change(screen.getByLabelText("모델"), { target: { value: "*custom" } });
    fireEvent.change(screen.getByLabelText("모델 이름"), { target: { value: "gpt-5.5-codex" } });
    expect(valuesOf()).toEqual({ runner: "codex", model: "gpt-5.5-codex" });
    cleanup();
    render(<Form initial={{ runner: "claude", model: "claude-opus-5-5" }} />);
    expect((screen.getByLabelText("모델 이름") as HTMLInputElement).value).toBe("claude-opus-5-5");
  });
});

describe("환경 점검: 실행기는 하나 이상", () => {
  const claude: ToolInfo = { name: "claude", required: false, runner: true, installed: true, version: "2", loggedIn: true, outdated: false, hint: null };
  const codex: ToolInfo = { ...claude, name: "codex", installed: false, version: null, loggedIn: null, outdated: null };
  const gh: ToolInfo = { name: "gh", required: true, installed: true, version: "gh", loggedIn: true, outdated: null, hint: null };

  it("하나가 준비되면 없는 실행기는 빨갛지 않다", () => {
    render(<ToolTable tools={[claude, codex, gh]} />);
    expect(screen.queryByTestId("no-runner")).toBeNull();
    const row = document.querySelector('tr[data-tool="codex"]') as HTMLElement;
    expect(row.className).not.toContain("row-bad");
    expect(row.textContent).toContain("실행기(하나 이상)");
  });

  it("하나도 준비되지 않으면 실행기 줄이 모두 빨갛고 안내가 보인다", () => {
    const tools = [{ ...claude, loggedIn: false }, codex, gh];
    render(<ToolTable tools={tools} />);
    expect(screen.getByTestId("no-runner").textContent).toContain("claude·codex");
    expect(toolProblem(tools[0], tools) && toolProblem(tools[1], tools)).toBe(true);
    expect(toolProblem(gh, tools)).toBe(false);
  });
});
