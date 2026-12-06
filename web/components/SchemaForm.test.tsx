import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SchemaForm } from "@/components/SchemaForm";
import { parseFormSchema } from "@/lib/schema";
import type { FormValues } from "@/lib/types";

afterEach(cleanup);

const SCHEMA = parseFormSchema({
  type: "object",
  properties: {
    runner: {
      type: "string",
      title: "실행기",
      description: "설계를 맡길 CLI",
      enum: ["claude", "codex"],
      "x-enum-titles": ["Claude", "Codex"],
      "x-widget": "select",
      default: "claude",
    },
    notes: { type: "string", title: "추가 지시", "x-widget": "textarea" },
    prefix: { type: "string", title: "브랜치 앞부분", maxLength: 40 },
    draft: { type: "boolean", title: "초안 PR" },
    issue: { type: "integer", title: "이슈 번호", minimum: 1 },
  },
  required: ["issue"],
})!;

function renderForm(values: FormValues, errors: Record<string, string> = {}) {
  const onChange = vi.fn<(values: FormValues) => void>();
  render(<SchemaForm parsed={SCHEMA} values={values} errors={errors} onChange={onChange} idPrefix="t" />);
  return onChange;
}

describe("SchemaForm", () => {
  it("renders a widget per field type in schema order", () => {
    renderForm({ runner: "codex", notes: "hi", prefix: "p/", draft: true, issue: 3 });
    const select = screen.getByLabelText("실행기") as HTMLSelectElement;
    expect(select.tagName).toBe("SELECT");
    expect([...select.options].map((o) => o.textContent)).toEqual(["(없음)", "Claude", "Codex"]);
    expect(select.selectedOptions[0].textContent).toBe("Codex");
    expect(screen.getByLabelText("추가 지시").tagName).toBe("TEXTAREA");
    expect((screen.getByLabelText("브랜치 앞부분") as HTMLInputElement).type).toBe("text");
    expect((screen.getByLabelText("초안 PR") as HTMLInputElement).checked).toBe(true);
    const issue = screen.getByLabelText(/이슈 번호/) as HTMLInputElement;
    expect(issue.type).toBe("number");
    expect(issue.value).toBe("3");
    expect(screen.getByText("설계를 맡길 CLI")).toBeTruthy();
    const order = [...document.querySelectorAll("[data-field]")].map((el) => el.getAttribute("data-field"));
    expect(order).toEqual(["runner", "notes", "prefix", "draft", "issue"]);
  });

  it("emits typed values", () => {
    const onChange = renderForm({ runner: "claude" });
    fireEvent.change(screen.getByLabelText("실행기"), { target: { value: "1" } });
    expect(onChange).toHaveBeenLastCalledWith({ runner: "codex" });
    fireEvent.change(screen.getByLabelText(/이슈 번호/), { target: { value: "42" } });
    expect(onChange).toHaveBeenLastCalledWith({ runner: "claude", issue: 42 });
    fireEvent.click(screen.getByLabelText("초안 PR"));
    expect(onChange).toHaveBeenLastCalledWith({ runner: "claude", draft: true });
  });

  it("shows errors and marks the field invalid", () => {
    renderForm({}, { issue: "필수 칸입니다" });
    const issue = screen.getByLabelText(/이슈 번호/);
    expect(issue.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByText("필수 칸입니다")).toBeTruthy();
  });

  it("renders schema text as plain text", () => {
    const parsed = parseFormSchema({
      type: "object",
      properties: { x: { type: "string", title: "<img src=x onerror=alert(1)>" } },
      required: [],
    })!;
    render(<SchemaForm parsed={parsed} values={{}} errors={{}} onChange={() => {}} idPrefix="x" />);
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeTruthy();
  });
});
