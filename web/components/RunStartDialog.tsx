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

/** 트리거 입력에 기본값과 미리 채울 값(입력 칸에 있는 이름만)을 넣는다. `complete`면 창 없이 바로 시작할 수 있다. */
export function presetInputs(graph: Graph, index: NodeTypeIndex, initialValues?: FormValues): { values: FormValues; complete: boolean } {
  const trigger = graph.nodes.map((n) => specOf(index, n)).find((spec) => spec?.trigger === true);
  const parsed = trigger ? parseFormSchema(trigger.runInputsSchema) : null;
  if (!parsed) return { values: {}, complete: true };
  const preset = Object.entries(initialValues ?? {}).filter(([name]) => name in parsed.schema.properties);
  const values = { ...defaultsOf(parsed.schema), ...Object.fromEntries(preset) };
  return { values, complete: Object.keys(validateValues(parsed.schema, values)).length === 0 };
}

interface RunTarget {
  flowId: string;
  flowName: string;
  graph: Graph;
  index: NodeTypeIndex;
  initialValues?: FormValues;
  sendGraph?: boolean;
}

/** 바로 실행: 미리 채운 값으로 입력이 다 채워지면 창 없이 시작하고, 아니면(또는 서버가 입력을 받지 않으면) 실행 창을 연다.
 * `view`는 오류·한도 알림과 실행 창: 실행 단추 가까이에 그린다. */
export function useQuickRun(onStarted: (run: RunDetail) => void) {
  const api = useApi();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [breach, setBreach] = useState<Breach | null>(null);
  const [dialog, setDialog] = useState<RunTarget | null>(null);

  const start = async (target: RunTarget) => {
    setError(null);
    setIssues([]);
    setBreach(null);
    const { values, complete } = presetInputs(target.graph, target.index, target.initialValues);
    if (!complete) {
      setDialog(target);
      return;
    }
    setBusy(true);
    try {
      const body = target.sendGraph ? { inputs: values, graph: target.graph } : { inputs: values };
      onStarted(await api.post<RunDetail>(`/api/flows/${encodeURIComponent(target.flowId)}/runs`, body));
    } catch (err) {
      if (err instanceof ApiError && err.code === "INVALID_RUN_INPUTS") {
        setDialog(target);
        return;
      }
      if (err instanceof ApiError && err.code === "FLOW_INVALID" && Array.isArray(err.extra.issues)) setIssues(err.extra.issues as Issue[]);
      const blocked = budgetBreachOf(err);
      if (blocked) setBreach(blocked);
      else setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const view = (
    <>
      {error && <StartError error={error} issues={issues} />}
      <BudgetBlock breach={breach} />
      {dialog && <RunStartDialog {...dialog} onClose={() => setDialog(null)} onStarted={onStarted} />}
    </>
  );
  return { start, busy, view };
}

function StartError({ error, issues }: { error: string; issues: Issue[] }) {
  return (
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
  );
}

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
  const [values, setValues] = useState<FormValues>(() => presetInputs(graph, index, initialValues).values);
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
          {error && <StartError error={error} issues={issues} />}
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
