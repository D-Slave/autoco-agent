import { describe, expect, it } from "vitest";
import { coerceInput, defaultsOf, enumOptions, parseFormSchema, validateValues, valuesFrom, widgetOf } from "@/lib/schema";

const AI_PARAMS = {
  type: "object",
  title: "AI",
  properties: {
    runner: {
      default: "claude",
      enum: ["claude", "codex"],
      title: "실행기",
      type: "string",
      "x-enum-titles": ["Claude", "Codex"],
      "x-widget": "select",
    },
    model: { default: "", maxLength: 64, pattern: "^[A-Za-z0-9._\\[\\]-]{0,64}$", title: "모델", type: "string" },
    extraInstructions: { default: "", maxLength: 4000, title: "추가 지시", type: "string", "x-widget": "textarea" },
  },
  required: [],
  additionalProperties: false,
};

const RUN_INPUTS = {
  type: "object",
  properties: {
    repo: { default: "", pattern: "^$|^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}$", title: "레포", type: "string" },
    issue: { minimum: 1, maximum: 1000000000, title: "이슈 번호", type: "integer" },
  },
  required: ["issue"],
  additionalProperties: false,
};

describe("parseFormSchema", () => {
  it("keeps property order and reads widgets", () => {
    const parsed = parseFormSchema(AI_PARAMS);
    expect(parsed).not.toBeNull();
    expect(Object.keys(parsed!.schema.properties)).toEqual(["runner", "model", "extraInstructions"]);
    expect(widgetOf(parsed!.schema.properties.runner)).toBe("select");
    expect(widgetOf(parsed!.schema.properties.model)).toBe("text");
    expect(widgetOf(parsed!.schema.properties.extraInstructions)).toBe("textarea");
    expect(enumOptions(parsed!.schema.properties.runner)).toEqual([
      { value: "claude", label: "Claude" },
      { value: "codex", label: "Codex" },
    ]);
  });

  it("reports unsupported fields instead of failing", () => {
    const parsed = parseFormSchema({ type: "object", properties: { a: { type: "array" }, b: { type: "boolean" } } });
    expect(parsed!.unsupported).toEqual(["a"]);
    expect(widgetOf(parsed!.schema.properties.b)).toBe("checkbox");
  });

  it("rejects non-object schemas", () => {
    expect(parseFormSchema(null)).toBeNull();
    expect(parseFormSchema({ type: "string" })).toBeNull();
  });
});

describe("values", () => {
  it("fills defaults and reads only simple values from params", () => {
    const { schema } = parseFormSchema(AI_PARAMS)!;
    expect(defaultsOf(schema)).toEqual({ runner: "claude", model: "", extraInstructions: "" });
    expect(valuesFrom(schema, { runner: "codex", model: { evil: true }, other: "x" })).toEqual({ runner: "codex" });
  });

  it("coerces number inputs", () => {
    const { schema } = parseFormSchema(RUN_INPUTS)!;
    expect(coerceInput(schema.properties.issue, "12")).toBe(12);
    expect(coerceInput(schema.properties.issue, "")).toBeUndefined();
    expect(coerceInput(schema.properties.repo, "octo/hello")).toBe("octo/hello");
  });

  it("validates required, range, integer, pattern and enum", () => {
    const { schema } = parseFormSchema(RUN_INPUTS)!;
    expect(validateValues(schema, { repo: "" })).toEqual({ issue: "필수 칸입니다" });
    expect(validateValues(schema, { repo: "octo/hello", issue: 3 })).toEqual({});
    expect(validateValues(schema, { repo: "not a repo", issue: 0 })).toEqual({
      repo: "형식이 맞지 않습니다",
      issue: "1 이상이어야 합니다",
    });
    expect(validateValues(schema, { issue: 1.5 })).toEqual({ issue: "정수를 넣으세요" });
    const ai = parseFormSchema(AI_PARAMS)!.schema;
    expect(validateValues(ai, { runner: "gpt" })).toEqual({ runner: "고를 수 있는 값이 아닙니다" });
    expect(validateValues(ai, { model: "x".repeat(65) }).model).toBe("64자 이하여야 합니다");
  });
});
