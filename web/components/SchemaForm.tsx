"use client";

import { useState } from "react";
import { RepoInput } from "@/components/RepoInput";
import { coerceInput, enumOptions, modelsFor, widgetOf, withFieldValue, type ParsedSchema } from "@/lib/schema";
import type { FieldSchema, FieldValue, FormValues, ModelChoice } from "@/lib/types";

/** 모델 고르기의 "직접 입력" 값. 모델 이름 모양(`MODEL_PATTERN`)에 없는 글자라 실제 이름과 겹치지 않는다. */
const CUSTOM_MODEL = "*custom";

/**
 * 속성 스키마(계약 2.1)로 그린 입력 칸. 값·오류 표시는 부모가 들고 있다.
 * 제목·설명은 서버 코드가 정한 글이지만 텍스트로만 그린다.
 */
export function SchemaForm({
  parsed,
  values,
  errors,
  onChange,
  idPrefix,
  disabled = false,
}: {
  parsed: ParsedSchema;
  values: FormValues;
  errors: Record<string, string>;
  onChange: (values: FormValues) => void;
  idPrefix: string;
  disabled?: boolean;
}) {
  const { schema, unsupported } = parsed;
  const names = Object.keys(schema.properties);

  const update = (name: string, value: FieldValue | undefined) => onChange(withFieldValue(schema, values, name, value));

  if (names.length === 0 && unsupported.length === 0) {
    return <p className="muted">설정할 속성이 없습니다.</p>;
  }

  return (
    <div className="schema-form">
      {names.map((name) => (
        <SchemaField
          key={name}
          id={`${idPrefix}-${name}`}
          name={name}
          field={schema.properties[name]}
          required={schema.required.includes(name)}
          value={values[name]}
          models={modelsFor(schema.properties[name], values)}
          runner={String(values[schema.properties[name]["x-runner-field"] ?? ""] ?? "")}
          error={errors[name]}
          disabled={disabled}
          onChange={(value) => update(name, value)}
        />
      ))}
      {unsupported.map((name) => (
        <p key={name} className="muted small">
          이 화면이 그리지 못하는 칸이 있습니다: {name}
        </p>
      ))}
    </div>
  );
}

function SchemaField({
  id,
  name,
  field,
  required,
  value,
  models,
  runner,
  error,
  disabled,
  onChange,
}: {
  id: string;
  name: string;
  field: FieldSchema;
  required: boolean;
  value: FieldValue | undefined;
  /** 모델 칸(`runner-model`)만: 고른 실행기와 그 알려진 모델 */
  models: ModelChoice[];
  runner: string;
  error: string | undefined;
  disabled: boolean;
  onChange: (value: FieldValue | undefined) => void;
}) {
  const widget = widgetOf(field);
  const label = field.title ?? name;
  const describedBy = [field.description ? `${id}-help` : null, error ? `${id}-error` : null].filter(Boolean).join(" ") || undefined;
  const common = {
    id,
    name,
    disabled,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": describedBy,
  } as const;

  let control;
  switch (widget) {
    case "checkbox":
      control = (
        <input {...common} type="checkbox" checked={value === true} onChange={(e) => onChange(e.target.checked)} />
      );
      break;
    case "select": {
      const options = enumOptions(field);
      const selected = options.findIndex((o) => o.value === value);
      control = (
        <select
          {...common}
          value={selected === -1 ? "" : String(selected)}
          onChange={(e) => {
            const index = Number(e.target.value);
            onChange(e.target.value === "" ? undefined : options[index]?.value);
          }}
        >
          {(selected === -1 || !required) && <option value="">{selected === -1 ? "고르세요" : "(없음)"}</option>}
          {options.map((option, index) => (
            <option key={String(option.value)} value={String(index)}>
              {option.label}
            </option>
          ))}
        </select>
      );
      break;
    }
    case "runner-model":
      // 실행기를 바꾸면 직접 입력 상태도 처음부터(모델 칸은 withFieldValue가 비운다)
      control = (
        <RunnerModelControl
          key={runner}
          common={common}
          field={field}
          label={label}
          models={models}
          value={typeof value === "string" ? value : ""}
          onChange={onChange}
        />
      );
      break;
    case "repo": {
      const { id: inputId, ...rest } = common;
      control = (
        <RepoInput
          id={inputId}
          value={typeof value === "string" ? value : ""}
          onChange={(text) => onChange(coerceInput(field, text))}
          inputProps={{ ...rest, maxLength: field.maxLength }}
        />
      );
      break;
    }
    case "textarea":
      control = (
        <textarea
          {...common}
          rows={4}
          value={typeof value === "string" ? value : value === undefined ? "" : String(value)}
          maxLength={field.maxLength}
          onChange={(e) => onChange(coerceInput(field, e.target.value))}
        />
      );
      break;
    case "number":
      control = (
        <input
          {...common}
          type="number"
          inputMode={field.type === "integer" ? "numeric" : "decimal"}
          step={field.type === "integer" ? 1 : "any"}
          min={field.minimum}
          max={field.maximum}
          value={value === undefined ? "" : String(value)}
          onChange={(e) => onChange(coerceInput(field, e.target.value))}
        />
      );
      break;
    default:
      control = (
        <input
          {...common}
          type="text"
          autoComplete="off"
          spellCheck={false}
          maxLength={field.maxLength}
          value={typeof value === "string" ? value : value === undefined ? "" : String(value)}
          onChange={(e) => onChange(coerceInput(field, e.target.value))}
        />
      );
  }

  return (
    <div className={widget === "checkbox" ? "field field-check" : "field"} data-field={name} data-widget={widget}>
      {widget === "checkbox" ? (
        <label htmlFor={id} className="check-label">
          {control}
          <span>
            {label}
            {required && <span className="required"> *</span>}
          </span>
        </label>
      ) : (
        <>
          <label htmlFor={id}>
            {label}
            {required && <span className="required"> *</span>}
          </label>
          {control}
        </>
      )}
      {field.description && (
        <p id={`${id}-help`} className="help">
          {field.description}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="field-error">
          {error}
        </p>
      )}
    </div>
  );
}

/** 실행기 노드의 모델: 고른 실행기의 알려진 모델 + 직접 입력(설계 P3 3.1). 비우면 CLI 기본 모델. */
function RunnerModelControl({
  common,
  field,
  label,
  models,
  value,
  onChange,
}: {
  common: { id: string; name: string; disabled: boolean; "aria-invalid": true | undefined; "aria-describedby": string | undefined };
  field: FieldSchema;
  label: string;
  models: ModelChoice[];
  value: string;
  onChange: (value: FieldValue | undefined) => void;
}) {
  const [custom, setCustom] = useState(value !== "" && !models.some((m) => m.id === value));
  return (
    <div className="runner-model">
      <select
        {...common}
        value={custom ? CUSTOM_MODEL : value}
        onChange={(e) => {
          if (e.target.value === CUSTOM_MODEL) {
            setCustom(true);
            return;
          }
          setCustom(false);
          onChange(e.target.value);
        }}
      >
        <option value="">CLI 기본 모델</option>
        {models.map((m) => (
          <option key={m.id} value={m.id}>
            {m.title}
          </option>
        ))}
        <option value={CUSTOM_MODEL}>직접 입력…</option>
      </select>
      {custom && (
        <input
          type="text"
          autoComplete="off"
          spellCheck={false}
          aria-label={`${label} 이름`}
          disabled={common.disabled}
          aria-invalid={common["aria-invalid"]}
          maxLength={field.maxLength}
          placeholder="모델 이름"
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </div>
  );
}
