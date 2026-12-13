"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { GuardedLink } from "@/components/AppShell";
import { BudgetBlock } from "@/components/BudgetViews";
import { ErrorBox, Notice, useNodeTypes } from "@/components/common";
import { issueHref } from "@/components/RepoLayout";
import {
  defaultFlowId,
  designSchema,
  triggerSchema,
  useDesignFlows,
  useDesignSettings,
  type DesignFlow,
} from "@/components/designData";
import { SchemaForm } from "@/components/SchemaForm";
import { useApi } from "@/components/SessionProvider";
import { SkillPicker, useSkills } from "@/components/SkillPicker";
import { ApiError, isRecord } from "@/lib/api";
import { budgetBreachOf, type Breach } from "@/lib/budget";
import { useLeaveGuard, useLoad } from "@/lib/hooks";
import { defaultsOf, validateValues, valuesFrom, type ParsedSchema } from "@/lib/schema";
import { describeSelection, designNodeOf, MAX_RUN_SKILL_BYTES, skillErrorText, skillIdsFrom, usable } from "@/lib/skills";
import type { DesignSettings, FormValues, Issue, RunDetail, Skill } from "@/lib/types";

/** 이슈 화면에서 연 설계: 레포·이슈를 고정하고, 시작하면 그 이슈 화면으로 돌아간다. */
export interface FixedIssue {
  repoId: string;
  repo: string;
  issue: number;
}

interface Initial {
  flowId: string | null;
  inputs: FormValues;
  design: FormValues;
  skills: string[];
  /** "같은 설정으로 다시"에서 지금은 쓸 수 없어 뺀 스킬 수 */
  dropped: number;
}

function designValues(schema: ParsedSchema, params: Record<string, unknown>): FormValues {
  return { ...defaultsOf(schema.schema), ...valuesFrom(schema.schema, params) };
}

function initialFrom(
  flows: DesignFlow[],
  settings: DesignSettings,
  skills: Skill[],
  design: ParsedSchema,
  inputsSchema: ParsedSchema | null,
  rerun: RunDetail | null,
  fixed: FixedIssue | null,
): Initial {
  const builtinIds = new Set(skills.filter((s) => s.builtin).map((s) => s.id));
  const keep = (ids: string[]) => ids.filter((id) => skills.some((s) => s.id === id && usable(s, "design")));
  const baseInputs: FormValues = { ...(inputsSchema ? defaultsOf(inputsSchema.schema) : {}), ...(fixed ? { repo: fixed.repo, issue: fixed.issue } : {}) };

  if (rerun) {
    const node = designNodeOf(rerun.graph.nodes);
    const wanted = skillIdsFrom(node?.params.skills, builtinIds);
    const kept = keep(wanted);
    const inputs: FormValues = fixed ? baseInputs : { ...baseInputs, ...(inputsSchema ? valuesFrom(inputsSchema.schema, rerun.inputs) : {}) };
    return {
      flowId: defaultFlowId(flows, rerun.flowId),
      inputs,
      design: designValues(design, node?.params ?? {}),
      skills: kept,
      dropped: wanted.length - kept.length,
    };
  }

  const flowId = defaultFlowId(flows, settings.flowId);
  const flow = flows.find((f) => f.id === flowId);
  const values = designValues(design, flow?.designNode.params ?? {});
  values.runner = settings.runner || values.runner;
  values.model = settings.model;
  values.language = settings.language;
  return { flowId, inputs: baseInputs, design: values, skills: keep(skillIdsFrom(settings.skills, builtinIds)), dropped: 0 };
}

/** 새 설계: 레포·이슈를 넣고 설계 흐름의 `ai.design` 속성만 이번 실행 사본에 바꿔 시작한다. */
export function NewDesignView({ rerunId, fixed = null }: { rerunId: string | null; fixed?: FixedIssue | null }) {
  const api = useApi();
  const nodeTypes = useNodeTypes();
  const flows = useDesignFlows();
  const settings = useDesignSettings();
  const skills = useSkills("design");
  const rerun = useLoad<RunDetail | null>(rerunId ? `rerun:${rerunId}` : "rerun:none", () =>
    rerunId ? api.get<RunDetail>(`/api/runs/${encodeURIComponent(rerunId)}`) : Promise.resolve(null),
  );

  const error = nodeTypes.error ?? flows.error ?? settings.error ?? skills.error ?? rerun.error;
  const retry = () => {
    nodeTypes.reload();
    flows.reload();
    settings.reload();
    skills.reload();
    rerun.reload();
  };

  let body;
  if (error) {
    body = <ErrorBox error={error} onRetry={retry} />;
  } else if (!nodeTypes.data || !flows.data || !settings.data || !skills.data || rerun.loading) {
    body = <p className="muted">불러오는 중…</p>;
  } else {
    const design = designSchema(nodeTypes.data.index);
    const inputsSchema = triggerSchema(nodeTypes.data.index);
    if (!design) {
      body = <Notice tone="bad">설계 노드 정보를 읽지 못했습니다. 서버 버전을 확인하세요.</Notice>;
    } else if (flows.data.length === 0) {
      body = (
        <div className="empty" data-testid="design-no-flow">
          <h2>설계 흐름이 없습니다</h2>
          <p>
            &lsquo;수동 시작&rsquo;과 &lsquo;AI 설계&rsquo; 노드를 하나씩 가진 흐름이 있어야 합니다. <GuardedLink href="/flows/">흐름</GuardedLink>에서 예제 흐름을
            다시 만들거나 새 흐름을 만드세요.
          </p>
        </div>
      );
    } else {
      const initial = initialFrom(flows.data, settings.data, skills.data.skills, design, inputsSchema, rerun.data, fixed);
      body = (
        <DesignForm
          flows={flows.data}
          skills={skills.data.skills}
          design={design}
          inputsSchema={inputsSchema}
          initial={initial}
          rerun={rerunId !== null}
          fixed={fixed}
        />
      );
    }
  }

  if (fixed) return body;
  return (
    <main>
      <div className="page-head">
        <h1>새 설계</h1>
      </div>
      {body}
    </main>
  );
}

function DesignForm({
  flows,
  skills,
  design,
  inputsSchema,
  initial,
  rerun,
  fixed,
}: {
  flows: DesignFlow[];
  skills: Skill[];
  design: ParsedSchema;
  inputsSchema: ParsedSchema | null;
  initial: Initial;
  rerun: boolean;
  fixed: FixedIssue | null;
}) {
  const api = useApi();
  const router = useRouter();
  const [flowId, setFlowId] = useState<string | null>(initial.flowId);
  const [inputs, setInputs] = useState<FormValues>(initial.inputs);
  const [values, setValues] = useState<FormValues>(initial.design);
  const [chosen, setChosen] = useState<string[]>(initial.skills);
  const [touched, setTouched] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [serverInputFields, setServerInputFields] = useState<string[]>([]);
  const [serverDesignFields, setServerDesignFields] = useState<string[]>([]);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [breach, setBreach] = useState<Breach | null>(null);
  const [busy, setBusy] = useState(false);

  useLeaveGuard(dirty && !busy);

  const flow = flows.find((f) => f.id === flowId) ?? null;
  const selection = describeSelection(chosen, skills, "design");

  const inputErrors: Record<string, string> = inputsSchema && touched ? validateValues(inputsSchema.schema, inputs) : {};
  for (const field of serverInputFields) if (!inputErrors[field]) inputErrors[field] = "서버가 받지 않은 값입니다";
  const designErrors: Record<string, string> = touched ? validateValues(design.schema, values) : {};
  for (const field of serverDesignFields) if (!designErrors[field]) designErrors[field] = "서버가 받지 않은 값입니다";

  const changeFlow = (next: string) => {
    const nextFlow = flows.find((f) => f.id === next);
    // 추가 지시를 손대지 않았으면 고른 흐름 노드의 값으로 바꾼다
    if (nextFlow && flow && values.extraInstructions === (flow.designNode.params.extraInstructions ?? "")) {
      const text = nextFlow.designNode.params.extraInstructions;
      setValues((v) => ({ ...v, extraInstructions: typeof text === "string" ? text : "" }));
    }
    setFlowId(next);
    setDirty(true);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setTouched(true);
    const clientInvalid =
      (inputsSchema && Object.keys(validateValues(inputsSchema.schema, inputs)).length > 0) ||
      Object.keys(validateValues(design.schema, values)).length > 0;
    if (clientInvalid || selection.missing.length > 0 || !flowId) return;
    setBusy(true);
    setError(null);
    setServerInputFields([]);
    setServerDesignFields([]);
    setIssues([]);
    setBreach(null);
    try {
      const run = await api.post<RunDetail>("/api/design/runs", {
        flowId,
        repo: inputs.repo ?? "",
        issue: inputs.issue,
        design: {
          runner: values.runner,
          model: values.model ?? "",
          skills: chosen,
          language: values.language,
          extraInstructions: values.extraInstructions ?? "",
        },
      });
      setDirty(false);
      router.push(fixed ? issueHref(fixed.repoId, fixed.issue, run.id) : `/runs/detail/?id=${encodeURIComponent(run.id)}`);
    } catch (err) {
      if (err instanceof ApiError) {
        const fields = err.fields;
        if (err.code === "INVALID_RUN_INPUTS") setServerInputFields(fields);
        if (err.code === "INVALID_REQUEST") {
          setServerInputFields(fields.filter((f) => !f.startsWith("design.")));
          setServerDesignFields(fields.filter((f) => f.startsWith("design.")).map((f) => f.slice("design.".length)));
        }
        if (err.code === "FLOW_INVALID" && Array.isArray(err.extra.issues)) {
          setIssues(err.extra.issues.filter(isRecord) as unknown as Issue[]);
        }
      }
      const blocked = budgetBreachOf(err);
      if (blocked) setBreach(blocked);
      else setError(skillErrorText(err));
      setBusy(false);
    }
  };

  const codexWithExternal = values.runner === "codex" && selection.external.length > 0;

  return (
    <form className="design-form" onSubmit={submit} noValidate data-testid="new-design-form">
      {rerun && <Notice tone="info">지난 설계의 설정(흐름·실행기·모델·스킬·추가 지시)으로 채웠습니다.</Notice>}
      {initial.dropped > 0 && (
        <Notice tone="warn">지난 설계에 쓴 스킬 {initial.dropped}개는 지금 지워졌거나 꺼져 있어 뺐습니다.</Notice>
      )}

      <section className="card">
        <h2>레포·이슈</h2>
        {fixed ? (
          <p data-testid="design-fixed-issue">
            <strong>{fixed.repo}</strong> #{fixed.issue}
          </p>
        ) : inputsSchema ? (
          <SchemaForm
            parsed={inputsSchema}
            values={inputs}
            errors={inputErrors}
            onChange={(next) => {
              setInputs(next);
              setDirty(true);
            }}
            idPrefix="design-input"
            disabled={busy}
          />
        ) : (
          <p className="muted">실행 입력 정보를 읽지 못했습니다.</p>
        )}
      </section>

      <section className="card">
        <h2>설계</h2>
        <div className="field">
          <label htmlFor="design-flow">설계 흐름</label>
          <select id="design-flow" value={flowId ?? ""} disabled={busy} onChange={(e) => changeFlow(e.target.value)}>
            {flows.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
                {f.valid ? "" : " (검증 문제)"}
              </option>
            ))}
          </select>
          <p className="help">이 흐름을 그대로 실행하되, 아래 설정만 이번 실행 사본에 넣습니다(흐름 원본은 바뀌지 않습니다).</p>
          {flow && !flow.valid && <p className="field-error">이 흐름은 검증 문제가 있어 시작할 수 없습니다. 흐름 편집에서 고치세요.</p>}
        </div>
        <SchemaForm
          parsed={design}
          values={values}
          errors={designErrors}
          onChange={(next) => {
            setValues(next);
            setDirty(true);
          }}
          idPrefix="design"
          disabled={busy}
        />
      </section>

      <section className="card">
        <h2>스킬</h2>
        <p className="help">내장 &lsquo;기본 설계&rsquo;(출력 형식 담당) 뒤에 고른 순서대로 붙습니다.</p>
        <SkillPicker
          skills={skills}
          value={chosen}
          onChange={(next) => {
            setChosen(next);
            setDirty(true);
          }}
          stage="design"
          disabled={busy}
          idPrefix="design"
        />
        {codexWithExternal && (
          <p className="warn-text small" data-testid="codex-warning">
            Codex 읽기 전용 샌드박스는 홈 폴더 전체를 읽을 수 있습니다. 외부 스킬과 함께 쓸 때는 내용을 꼭 확인하세요.
          </p>
        )}
      </section>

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
        <button
          type="submit"
          className="btn btn-primary"
          disabled={busy || !flow || !flow.valid || selection.missing.length > 0 || selection.totalSize > MAX_RUN_SKILL_BYTES}
        >
          {busy ? "시작하는 중…" : "설계 시작"}
        </button>
      </div>
    </form>
  );
}
