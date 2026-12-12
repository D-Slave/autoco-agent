// 속성 스키마(계약 2.1, JSON Schema의 작은 부분집합)를 읽고 값을 검사한다. 서버가 같은 모델로 다시 검사한다.

import { isRecord } from "@/lib/api";
import type { FieldSchema, FieldType, FieldValue, FormSchema, FormValues, ModelChoice, SkillStage } from "@/lib/types";

const FIELD_TYPES: readonly FieldType[] = ["string", "integer", "number", "boolean"];

function isFieldValue(value: unknown): value is FieldValue {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean";
}

function optionalString(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

function optionalNumber(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

/** 칸 하나. 지원하지 않는 모양이면 null(화면은 "지원하지 않는 칸"으로 보인다). */
export function parseField(raw: unknown): FieldSchema | null {
  if (!isRecord(raw) || typeof raw.type !== "string" || !FIELD_TYPES.includes(raw.type as FieldType)) return null;
  const field: FieldSchema = { type: raw.type as FieldType };
  field.title = optionalString(raw.title);
  field.description = optionalString(raw.description);
  if (isFieldValue(raw.default)) field.default = raw.default;
  if (Array.isArray(raw.enum)) field.enum = raw.enum.filter(isFieldValue);
  field.minimum = optionalNumber(raw.minimum);
  field.maximum = optionalNumber(raw.maximum);
  field.minLength = optionalNumber(raw.minLength);
  field.maxLength = optionalNumber(raw.maxLength);
  field.pattern = optionalString(raw.pattern);
  field["x-widget"] = optionalString(raw["x-widget"]);
  if (Array.isArray(raw["x-enum-titles"])) {
    field["x-enum-titles"] = raw["x-enum-titles"].filter((t): t is string => typeof t === "string");
  }
  field["x-runner-field"] = optionalString(raw["x-runner-field"]);
  if (isRecord(raw["x-models"])) field["x-models"] = parseModels(raw["x-models"]);
  return field;
}

/** 실행기별 알려진 모델(`x-models`). 모양이 틀린 항목은 버린다. */
function parseModels(raw: Record<string, unknown>): Record<string, ModelChoice[]> {
  const models: Record<string, ModelChoice[]> = {};
  for (const [runner, list] of Object.entries(raw)) {
    if (!Array.isArray(list)) continue;
    models[runner] = list.filter(
      (m): m is ModelChoice => isRecord(m) && typeof m.id === "string" && typeof m.title === "string",
    );
  }
  return models;
}

/** 스킬 고르기 칸(`type: array`, `x-widget: skill-picker`, 설계 페이지 API 6장). */
export interface SkillFieldSchema {
  name: string;
  title: string;
  description?: string;
  /** 그 단계 스킬만 고른다. 스킬 노드(`x-skill-single`)는 단계가 없다(이은 AI 작업 노드가 정한다) */
  stage: SkillStage | null;
  maxItems: number;
  /** 스킬 노드: 스킬 하나만(P4 API 1.3) */
  single: boolean;
}

const SKILL_STAGES: readonly SkillStage[] = ["design", "implement", "review", "test"];

function parseSkillField(name: string, raw: unknown): SkillFieldSchema | null {
  if (!isRecord(raw) || raw.type !== "array" || raw["x-widget"] !== "skill-picker") return null;
  const single = raw["x-skill-single"] === true;
  const stage = raw["x-skill-stage"];
  const known = typeof stage === "string" && SKILL_STAGES.includes(stage as SkillStage);
  if (!known && !single) return null;
  const maxItems = optionalNumber(raw.maxItems);
  return {
    name,
    title: optionalString(raw.title) ?? name,
    description: optionalString(raw.description),
    stage: known ? (stage as SkillStage) : null,
    maxItems: single ? 1 : maxItems !== undefined && maxItems > 0 ? Math.floor(maxItems) : 8,
    single,
  };
}

/** 짧은 글 목록 칸(`type: array`, `x-widget: string-list`, P1 API 1.1). 예: 무시할 검사 이름. */
export interface ListFieldSchema {
  name: string;
  title: string;
  description?: string;
  maxItems: number;
  itemMaxLength: number;
}

function parseListField(name: string, raw: unknown): ListFieldSchema | null {
  if (!isRecord(raw) || raw.type !== "array" || raw["x-widget"] !== "string-list") return null;
  if (!isRecord(raw.items) || raw.items.type !== "string") return null;
  const maxItems = optionalNumber(raw.maxItems);
  const itemMax = optionalNumber(raw.items.maxLength);
  return {
    name,
    title: optionalString(raw.title) ?? name,
    description: optionalString(raw.description),
    maxItems: maxItems !== undefined && maxItems > 0 ? Math.floor(maxItems) : 50,
    itemMaxLength: itemMax !== undefined && itemMax > 0 ? Math.floor(itemMax) : 200,
  };
}

/** 저장된 params(신뢰하지 않음)에서 글 목록 값만 꺼낸다. */
export function stringListFrom(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

export interface ParsedSchema {
  schema: FormSchema;
  /** 그리지 못하는 칸 이름 */
  unsupported: string[];
  /** 스킬 고르기 칸(SchemaForm 밖에서 SkillPicker로 그린다) */
  skillFields: SkillFieldSchema[];
  /** 글 목록 칸(SchemaForm 밖에서 StringListField로 그린다) */
  listFields: ListFieldSchema[];
}

export function parseFormSchema(raw: unknown): ParsedSchema | null {
  if (!isRecord(raw) || raw.type !== "object") return null;
  const properties: Record<string, FieldSchema> = {};
  const unsupported: string[] = [];
  const skillFields: SkillFieldSchema[] = [];
  const listFields: ListFieldSchema[] = [];
  if (isRecord(raw.properties)) {
    for (const [name, value] of Object.entries(raw.properties)) {
      const field = parseField(value);
      const skillField = field ? null : parseSkillField(name, value);
      const listField = field || skillField ? null : parseListField(name, value);
      if (field) properties[name] = field;
      else if (skillField) skillFields.push(skillField);
      else if (listField) listFields.push(listField);
      else unsupported.push(name);
    }
  }
  const required = Array.isArray(raw.required) ? raw.required.filter((r): r is string => typeof r === "string") : [];
  return {
    schema: { type: "object", title: optionalString(raw.title), properties, required },
    unsupported,
    skillFields,
    listFields,
  };
}

/** 스키마에서 칸 몇 개만 남긴 사본(설계 화면이 ai.design 속성 중 일부만 그릴 때). */
export function pickFields(parsed: ParsedSchema, names: readonly string[]): ParsedSchema {
  const properties: Record<string, FieldSchema> = {};
  for (const name of names) {
    const field = parsed.schema.properties[name];
    if (field) properties[name] = field;
  }
  return {
    schema: { ...parsed.schema, properties, required: parsed.schema.required.filter((r) => names.includes(r)) },
    unsupported: [],
    skillFields: [],
    listFields: [],
  };
}

/** 고른 실행기의 알려진 모델(실행기 노드의 모델 칸). 실행기를 모르면 빈 목록. */
export function modelsFor(field: FieldSchema, values: FormValues): ModelChoice[] {
  const runnerField = field["x-runner-field"];
  const runner = runnerField ? values[runnerField] : undefined;
  return typeof runner === "string" ? (field["x-models"]?.[runner] ?? []) : [];
}

/**
 * 칸 하나를 바꾼 값. 실행기 칸을 바꾸면 거기에 딸린 모델 칸을 비운다(맞지 않는 조합을 만들지 않는다, 설계 P3 1장).
 */
export function withFieldValue(schema: FormSchema, values: FormValues, name: string, value: FieldValue | undefined): FormValues {
  const next: FormValues = { ...values };
  if (value === undefined) delete next[name];
  else next[name] = value;
  if (values[name] !== value) {
    for (const [other, field] of Object.entries(schema.properties)) {
      if (field["x-widget"] === "runner-model" && field["x-runner-field"] === name) next[other] = "";
    }
  }
  return next;
}

/** 기본값으로 채운 값. 기본값이 없는 칸은 비워 둔다. */
export function defaultsOf(schema: FormSchema): FormValues {
  const values: FormValues = {};
  for (const [name, field] of Object.entries(schema.properties)) {
    if (field.default !== undefined) values[name] = field.default;
  }
  return values;
}

/** 저장된 params(신뢰하지 않음)에서 스키마 칸의 단순 값만 꺼낸다. */
export function valuesFrom(schema: FormSchema, params: Record<string, unknown>): FormValues {
  const values: FormValues = {};
  for (const name of Object.keys(schema.properties)) {
    const value = params[name];
    if (isFieldValue(value)) values[name] = value;
  }
  return values;
}

export function enumOptions(field: FieldSchema): { value: FieldValue; label: string }[] {
  const titles = field["x-enum-titles"] ?? [];
  return (field.enum ?? []).map((value, index) => ({ value, label: titles[index] ?? String(value) }));
}

export type WidgetKind = "checkbox" | "select" | "textarea" | "number" | "text" | "runner-model" | "repo";

export function widgetOf(field: FieldSchema): WidgetKind {
  if (field.type === "boolean") return "checkbox";
  if (field.type === "string" && field["x-widget"] === "runner-model" && field["x-runner-field"]) return "runner-model";
  if ((field.enum && field.enum.length > 0) || field["x-widget"] === "select") return "select";
  if (field.type === "integer" || field.type === "number") return "number";
  if (field["x-widget"] === "textarea") return "textarea";
  // 레포 고르는 칸(설계 P4 4.4): 등록한 레포 목록 + 직접 입력
  if (field.type === "string" && field["x-widget"] === "repo") return "repo";
  return "text";
}

/**
 * 입력 칸의 글을 값으로. 숫자 칸은 숫자로 바꾸고, 바꿀 수 없으면 글 그대로 둔다(검사에서 오류로 보인다).
 * 빈 글은 undefined(값 없음).
 */
export function coerceInput(field: FieldSchema, text: string): FieldValue | undefined {
  if (field.type === "integer" || field.type === "number") {
    if (text.trim() === "") return undefined;
    const parsed = Number(text);
    return Number.isFinite(parsed) ? parsed : text;
  }
  return text;
}

function compilePattern(pattern: string): RegExp | null {
  try {
    return new RegExp(pattern, "u");
  } catch {
    try {
      return new RegExp(pattern);
    } catch {
      return null;
    }
  }
}

/** 칸 하나 검사. 문제가 없으면 null. */
export function validateField(field: FieldSchema, value: FieldValue | undefined, required: boolean): string | null {
  if (value === undefined || (value === "" && field.type !== "string")) {
    return required ? "필수 칸입니다" : null;
  }
  if (field.enum && field.enum.length > 0 && !field.enum.includes(value)) return "고를 수 있는 값이 아닙니다";
  switch (field.type) {
    case "boolean":
      return typeof value === "boolean" ? null : "참/거짓 값이어야 합니다";
    case "integer":
    case "number": {
      if (typeof value !== "number") return "숫자를 넣으세요";
      if (field.type === "integer" && !Number.isInteger(value)) return "정수를 넣으세요";
      if (field.minimum !== undefined && value < field.minimum) return `${field.minimum} 이상이어야 합니다`;
      if (field.maximum !== undefined && value > field.maximum) return `${field.maximum} 이하여야 합니다`;
      return null;
    }
    case "string": {
      if (typeof value !== "string") return "글을 넣으세요";
      if (required && value === "" && (field.minLength ?? 0) > 0) return "필수 칸입니다";
      const length = [...value].length;
      if (field.minLength !== undefined && length < field.minLength) return `${field.minLength}자 이상이어야 합니다`;
      if (field.maxLength !== undefined && length > field.maxLength) return `${field.maxLength}자 이하여야 합니다`;
      if (field.pattern !== undefined) {
        const regex = compilePattern(field.pattern);
        if (regex && !regex.test(value)) return "형식이 맞지 않습니다";
      }
      return null;
    }
  }
}

export function validateValues(schema: FormSchema, values: FormValues): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const [name, field] of Object.entries(schema.properties)) {
    const message = validateField(field, values[name], schema.required.includes(name));
    if (message) errors[name] = message;
  }
  return errors;
}
