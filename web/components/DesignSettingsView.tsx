"use client";

import { useState, type FormEvent } from "react";
import { ErrorBox, Notice, useNodeTypes } from "@/components/common";
import { defaultFlowId, designSchema, useDesignFlows, useDesignSettings, type DesignFlow } from "@/components/designData";
import { SchemaForm } from "@/components/SchemaForm";
import { useApi } from "@/components/SessionProvider";
import { SkillPicker, useSkills } from "@/components/SkillPicker";
import { ApiError, errorText } from "@/lib/api";
import { useLeaveGuard } from "@/lib/hooks";
import { setLeaveGuard } from "@/lib/leaveGuard";
import { defaultsOf, validateValues, valuesFrom, type ParsedSchema } from "@/lib/schema";
import { docPathProblem, skillIdsFrom } from "@/lib/skills";
import type { DesignLanguage, DesignSettings, FormValues, Skill } from "@/lib/types";

const SETTING_FIELDS = ["runner", "model", "language"] as const;

/** 설계 기본값: 기본 흐름·실행기·모델·문서 언어·스킬 묶음·설계 문서 경로. */
export function DesignSettingsView() {
  const nodeTypes = useNodeTypes();
  const flows = useDesignFlows();
  const settings = useDesignSettings();
  const skills = useSkills("design");
  const error = nodeTypes.error ?? flows.error ?? settings.error ?? skills.error;

  let body;
  if (error) {
    body = (
      <ErrorBox
        error={error}
        onRetry={() => {
          nodeTypes.reload();
          flows.reload();
          settings.reload();
          skills.reload();
        }}
      />
    );
  } else if (!nodeTypes.data || !flows.data || !settings.data || !skills.data) {
    body = <p className="muted">불러오는 중…</p>;
  } else {
    const schema = designSchema(nodeTypes.data.index, SETTING_FIELDS);
    body = schema ? (
      <SettingsForm
        key={`${settings.data.version}`}
        initial={settings.data}
        flows={flows.data}
        skills={skills.data.skills}
        schema={schema}
        onSaved={(next) => settings.setData(() => next)}
        onReload={settings.reload}
      />
    ) : (
      <Notice tone="bad">설계 노드 정보를 읽지 못했습니다.</Notice>
    );
  }

  return (
    <main>
      <div className="page-head">
        <h1>기본값</h1>
      </div>
      <p className="muted small">새 설계 화면에 미리 채우는 값입니다. 흐름 원본은 바뀌지 않습니다.</p>
      {body}
    </main>
  );
}

function SettingsForm({
  initial,
  flows,
  skills,
  schema,
  onSaved,
  onReload,
}: {
  initial: DesignSettings;
  flows: DesignFlow[];
  skills: Skill[];
  schema: ParsedSchema;
  onSaved: (next: DesignSettings) => void;
  onReload: () => void;
}) {
  const api = useApi();
  const builtinIds = new Set(skills.filter((s) => s.builtin).map((s) => s.id));
  const [flowId, setFlowId] = useState<string | null>(initial.flowId);
  const [values, setValues] = useState<FormValues>(() => ({
    ...defaultsOf(schema.schema),
    ...valuesFrom(schema.schema, { runner: initial.runner, model: initial.model, language: initial.language }),
  }));
  const [chosen, setChosen] = useState<string[]>(() => skillIdsFrom(initial.skills, builtinIds));
  const [docPath, setDocPath] = useState(initial.docPath);
  const [dirty, setDirty] = useState(false);
  const [touched, setTouched] = useState(false);
  const [serverFields, setServerFields] = useState<string[]>([]);
  const [banner, setBanner] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const [conflict, setConflict] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  useLeaveGuard(dirty);

  const touch = () => {
    setDirty(true);
    setBanner(null);
  };

  const errors: Record<string, string> = touched ? validateValues(schema.schema, values) : {};
  for (const f of serverFields) if (SETTING_FIELDS.includes(f as (typeof SETTING_FIELDS)[number]) && !errors[f]) errors[f] = "서버가 받지 않은 값입니다";
  const docError = docPathProblem(docPath) ?? (serverFields.includes("docPath") ? "서버가 받지 않은 값입니다" : null);
  const effectiveFlow = defaultFlowId(flows, flowId);

  const save = async (version: number) => {
    setTouched(true);
    if (Object.keys(validateValues(schema.schema, values)).length > 0 || docPathProblem(docPath)) return;
    setBusy(true);
    setBanner(null);
    setServerFields([]);
    try {
      const next = await api.put<DesignSettings>("/api/design/settings", {
        flowId,
        runner: values.runner,
        model: values.model ?? "",
        language: values.language as DesignLanguage,
        skills: chosen,
        docPath,
        version,
      });
      setDirty(false);
      setLeaveGuard(null);
      setConflict(null);
      onSaved(next);
    } catch (err) {
      if (err instanceof ApiError && err.code === "VERSION_CONFLICT") setConflict(err.currentVersion ?? version + 1);
      else {
        if (err instanceof ApiError && err.code === "INVALID_REQUEST") setServerFields(err.fields);
        setBanner({ tone: "bad", text: errorText(err) });
      }
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void save(initial.version);
  };

  return (
    <form className="design-form" onSubmit={submit} noValidate data-testid="design-settings-form">
      {initial.version > 0 && !dirty && !banner && <p className="muted small">저장된 기본값(버전 {initial.version})</p>}
      {conflict !== null && (
        <div className="alert alert-warn" role="alert">
          <span>다른 곳에서 먼저 저장했습니다(지금 버전 {conflict}).</span>
          <button
            type="button"
            className="btn btn-small"
            onClick={() => {
              setDirty(false);
              setLeaveGuard(null);
              onReload();
            }}
          >
            다시 불러오기
          </button>
          <button type="button" className="btn btn-small btn-danger" onClick={() => void save(conflict)}>
            내 값으로 덮어쓰기
          </button>
        </div>
      )}
      {banner && <Notice tone={banner.tone}>{banner.text}</Notice>}

      <section className="card">
        <h2>설계</h2>
        <div className="field">
          <label htmlFor="settings-flow">기본 설계 흐름</label>
          <select
            id="settings-flow"
            value={flowId ?? ""}
            onChange={(e) => {
              setFlowId(e.target.value === "" ? null : e.target.value);
              touch();
            }}
            aria-invalid={serverFields.includes("flowId") ? true : undefined}
          >
            <option value="">자동({flows.find((f) => f.id === defaultFlowId(flows, null))?.name ?? "없음"})</option>
            {flows.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </select>
          {flowId !== null && effectiveFlow !== flowId && <p className="field-error">저장한 흐름이 지금은 설계 흐름이 아닙니다(지워졌거나 바뀜).</p>}
          {serverFields.includes("flowId") && <p className="field-error">없는 흐름입니다</p>}
        </div>
        <SchemaForm
          parsed={schema}
          values={values}
          errors={errors}
          onChange={(next) => {
            setValues(next);
            touch();
          }}
          idPrefix="settings"
          disabled={busy}
        />
      </section>

      <section className="card">
        <h2>기본 스킬 묶음</h2>
        <p className="help">새 설계에 미리 고릅니다. 내장 &lsquo;기본 설계&rsquo;는 넣지 않아도 늘 들어갑니다.</p>
        <SkillPicker
          skills={skills}
          value={chosen}
          onChange={(next) => {
            setChosen(next);
            touch();
          }}
          stage="design"
          disabled={busy}
          idPrefix="settings"
        />
      </section>

      <section className="card">
        <h2>설계 문서</h2>
        <div className="field">
          <label htmlFor="settings-doc-path">설계 문서 경로</label>
          <input
            id="settings-doc-path"
            type="text"
            value={docPath}
            maxLength={200}
            autoComplete="off"
            spellCheck={false}
            aria-invalid={touched && docError ? true : undefined}
            aria-describedby="settings-doc-path-help"
            onChange={(e) => {
              setDocPath(e.target.value);
              touch();
            }}
          />
          <p id="settings-doc-path-help" className="help">
            설계 PR이 문서를 둘 레포 안 경로 틀. <code>{"{date}"}</code>(UTC YYYY-MM-DD)·<code>{"{number}"}</code>(이슈 번호)만 쓸 수 있고 <code>.md</code>로 끝나야
            합니다. 예: <code>{"docs/specs/{date}-issue-{number}.md"}</code>
          </p>
          {touched && docError && <p className="field-error">{docError}</p>}
        </div>
      </section>

      <div className="row end">
        {dirty && <span className="badge tone-warn">저장 안 됨</span>}
        <button type="submit" className="btn btn-primary" disabled={busy || !dirty}>
          {busy ? "저장하는 중…" : "저장"}
        </button>
      </div>
    </form>
  );
}
