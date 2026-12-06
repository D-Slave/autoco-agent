"use client";

import { coerceInput, enumOptions, widgetOf, type ParsedSchema } from "@/lib/schema";
import type { FieldSchema, FieldValue, FormValues } from "@/lib/types";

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

  const update = (name: string, value: FieldValue | undefined) => {
    const next: FormValues = { ...values };
    if (value === undefined) delete next[name];
    else next[name] = value;
    onChange(next);
  };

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
  error,
  disabled,
  onChange,
}: {
  id: string;
  name: string;
  field: FieldSchema;
  required: boolean;
  value: FieldValue | undefined;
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
