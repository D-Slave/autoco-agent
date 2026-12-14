"use client";

import { useState, type FormEvent } from "react";
import { BudgetBlock } from "@/components/BudgetViews";
import { useApi } from "@/components/SessionProvider";
import { SchemaForm } from "@/components/SchemaForm";
import { ApiError, errorText } from "@/lib/api";
import { budgetBreachOf, type Breach } from "@/lib/budget";
import { specOf, type NodeTypeIndex } from "@/lib/graph";
import { defaultsOf, parseFormSchema, validateValues } from "@/lib/schema";
import type { FormValues, Graph, Issue, RunDetail } from "@/lib/types";

/** 흐름 실행 시작: 트리거 노드의 runInputsSchema로 입력 칸을 그린다. */
export function RunStartDialog({
  flowId,
  flowName,
  graph,
  index,
  initialValues,
  sendGraph = false,
  onClose,
  onStarted,
}: {
  flowId: string;
  flowName: string;
  graph: Graph;
  index: NodeTypeIndex;
  /** 미리 채울 입력(예: 이슈 보드의 레포·이슈 번호). 입력 칸에 있는 이름만 쓴다. */
  initialValues?: FormValues;
  /** 저장한 흐름 대신 `graph`(이번 실행에만 고친 그래프)로 실행한다. */
  sendGraph?: boolean;
  onClose: () => void;
  onStarted: (run: RunDetail) => void;
}) {
  const api = useApi();
  const trigger = graph.nodes.map((n) => specOf(index, n)).find((spec) => spec?.trigger === true);
  const parsed = trigger ? parseFormSchema(trigger.runInputsSchema) : null;
  const [values, setValues] = useState<FormValues>(() => {
    if (!parsed) return {};
    const preset = Object.entries(initialValues ?? {}).filter(([name]) => name in parsed.schema.properties);
    return { ...defaultsOf(parsed.schema), ...Object.fromEntries(preset) };
  });
  const [touched, setTouched] = useState(false);
  const [serverFields, setServerFields] = useState<string[]>([]);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [breach, setBreach] = useState<Breach | null>(null);

  const clientErrors = parsed && touched ? validateValues(parsed.schema, values) : {};
  const errors: Record<string, string> = { ...clientErrors };
  for (const field of serverFields) {
    if (!errors[field]) errors[field] = "서버가 받지 않은 값입니다";
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setTouched(true);
    if (parsed && Object.keys(validateValues(parsed.schema, values)).length > 0) return;
    setBusy(true);
    setError(null);
    setServerFields([]);
    setIssues([]);
    setBreach(null);
    try {
      const run = await api.post<RunDetail>(`/api/flows/${encodeURIComponent(flowId)}/runs`, sendGraph ? { inputs: values, graph } : { inputs: values });
      onStarted(run);
    } catch (err) {
      if (err instanceof ApiError && err.code === "INVALID_RUN_INPUTS") setServerFields(err.fields);
      if (err instanceof ApiError && err.code === "FLOW_INVALID" && Array.isArray(err.extra.issues)) {
        setIssues(err.extra.issues as Issue[]);
      }
      const blocked = budgetBreachOf(err);
      if (blocked) setBreach(blocked);
      else setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="dialog-backdrop" role="presentation" onClick={onClose}>
      <div
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="run-start-title"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
        }}
      >
        <h2 id="run-start-title">실행 시작</h2>
        <p className="muted">{flowName}</p>
        <form onSubmit={submit} noValidate>
          {parsed ? (
            <SchemaForm parsed={parsed} values={values} errors={errors} onChange={setValues} idPrefix="run-input" disabled={busy} />
          ) : (
            <p className="muted">이 흐름에는 실행 입력이 없습니다.</p>
          )}
          {error && (
            <div className="alert alert-bad" role="alert">
              {error}
              {issues.length > 0 && (
                <ul>
                  {issues.map((issue, i) => (
                    <li key={i}>
                      {issue.message}
                      {issue.nodeId !== null && <span className="muted"> ({issue.nodeId})</span>}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          <BudgetBlock breach={breach} />
          <div className="row end">
            <button type="button" className="btn" onClick={onClose} disabled={busy}>
              닫기
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "시작하는 중…" : "실행"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
