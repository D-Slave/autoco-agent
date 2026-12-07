"use client";

import { useState } from "react";
import type { ListFieldSchema } from "@/lib/schema";

/** 짧은 글 목록 칸(`x-widget: string-list`). 빈 글·겹치는 글은 더하지 않는다. 글은 텍스트로만 그린다. */
export function StringListField({
  field,
  value,
  onChange,
  idPrefix,
  disabled = false,
}: {
  field: ListFieldSchema;
  value: string[];
  onChange: (next: string[]) => void;
  idPrefix: string;
  disabled?: boolean;
}) {
  const [draft, setDraft] = useState("");
  const text = draft.trim();
  const full = value.length >= field.maxItems;
  const duplicate = text !== "" && value.includes(text);
  const tooLong = [...text].length > field.itemMaxLength;

  const add = () => {
    if (text === "" || duplicate || tooLong || full) return;
    onChange([...value, text]);
    setDraft("");
  };

  return (
    <fieldset className="field string-list" data-field={field.name} data-widget="string-list">
      <legend>{field.title}</legend>
      {field.description && <p className="help">{field.description}</p>}
      {value.length > 0 && (
        <ul className="string-list-items">
          {value.map((item, index) => (
            <li key={`${index}:${item}`}>
              <code>{item}</code>
              <button
                type="button"
                className="btn btn-small"
                aria-label={`${item} 빼기`}
                disabled={disabled}
                onClick={() => onChange(value.filter((_, i) => i !== index))}
              >
                빼기
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="row">
        <label className="sr-only" htmlFor={`${idPrefix}-new`}>
          {field.title}에 더할 글
        </label>
        <input
          id={`${idPrefix}-new`}
          type="text"
          autoComplete="off"
          spellCheck={false}
          value={draft}
          disabled={disabled || full}
          aria-invalid={duplicate || tooLong ? true : undefined}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              add();
            }
          }}
        />
        <button type="button" className="btn btn-small" disabled={disabled || full || text === "" || duplicate || tooLong} onClick={add}>
          더하기
        </button>
      </div>
      {duplicate && <p className="field-error small">이미 있는 글입니다</p>}
      {tooLong && <p className="field-error small">{field.itemMaxLength}자까지입니다</p>}
      {full && <p className="muted small">{field.maxItems}개까지 넣을 수 있습니다</p>}
    </fieldset>
  );
}
