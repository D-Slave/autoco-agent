"use client";

/**
 * 단계 블록 화면(설계 docs/specs/2026-12-18-stage-blocks.md 5장): 블록 카드 한 줄, 꺼진 블록 목록, 고른 블록 설정.
 * 그래프는 서버가 단계 설정으로 만든다. 여기서는 단계 설정만 고친다.
 */

import { useEffect, useState } from "react";
import { SchemaForm } from "@/components/SchemaForm";
import { useApi } from "@/components/SessionProvider";
import { SkillPickerField } from "@/components/SkillPicker";
import { statusLabel, toneOf } from "@/lib/format";
import { issueText, typeKey, type NodeTypeIndex } from "@/lib/graph";
import { runnerSummary } from "@/lib/runners";
import { defaultsOf, parseFormSchema, pickFields, valuesFrom } from "@/lib/schema";
import {
  BLOCKS,
  LOOP_MAX,
  blockSummary,
  disableBlocker,
  enableBlocker,
  isEnabled,
  loopSummary,
  setBlock,
  taskBlocker,
  type BlockId,
  type BlockRunState,
  type Runner,
  type Stages,
} from "@/lib/stages";
import type { FormValues, Graph, Issue } from "@/lib/types";

export interface InferredStages {
  stages: Stages | null;
  /** 그래프의 노드 id → 단계 설정의 노드 id */
  roles: Record<string, string>;
}

/** 그래프(실행 그래프 등)를 단계 블록으로 나타낼 수 있는지 서버에 묻는다(POST /api/flows/infer). 묻는 중이면 undefined. */
export function useInferredStages(graph: Graph | null): InferredStages | null | undefined {
  const api = useApi();
  // 같은 그래프를 다른 객체로 받아도 다시 묻지 않게 글로 비교한다
  const key = graph ? JSON.stringify(graph) : null;
  const [result, setResult] = useState<{ key: string; value: InferredStages | null } | null>(null);
  useEffect(() => {
    if (key === null) return;
    let alive = true;
    api.post<InferredStages>("/api/flows/infer", { graph: JSON.parse(key) as Graph }).then(
      (value) => {
        if (alive) setResult({ key, value: value.stages ? value : null });
      },
      () => {
        if (alive) setResult({ key, value: null });
      },
    );
    return () => {
      alive = false;
    };
  }, [api, key]);
  if (key === null) return null;
  return result && result.key === key ? result.value : undefined;
}

export function runnerTitleOf(index: NodeTypeIndex): (runner: Runner, model: string) => string {
  const spec = index.get(typeKey("runner.select", 1));
  return (runner, model) => {
    const summary = spec
      ? runnerSummary(spec, { id: "runner", type: "runner.select", typeVersion: 1, params: { runner, model }, position: { x: 0, y: 0 } })
      : null;
    return summary ? `${summary.title} · ${summary.model}` : runner;
  };
}

export function StageBoard({
  stages,
  index,
  selected,
  onSelect,
  issues,
  runState,
}: {
  stages: Stages;
  index: NodeTypeIndex;
  selected: BlockId | null;
  onSelect: (block: BlockId | null) => void;
  issues: Map<BlockId | null, Issue[]>;
  /** 실행 상태(이슈 화면·실행 상세). 있으면 블록 색과 상태 표시 */
  runState?: Map<BlockId, BlockRunState>;
}) {
  const runnerTitle = runnerTitleOf(index);
  const loops = loopSummary(stages);
  const general = issues.get(null) ?? [];
  return (
    <div className="stage-board" data-testid="stage-board">
      <ol className="stage-row" aria-label="단계">
        {BLOCKS.map((block, i) => {
          const on = isEnabled(stages, block.id);
          const count = issues.get(block.id)?.length ?? 0;
          const run = runState?.get(block.id);
          return (
            <li key={block.id} className="stage-item">
              {i > 0 && (
                <span className="stage-arrow" aria-hidden="true">
                  →
                </span>
              )}
              <button
                type="button"
                className={`stage-card${on ? "" : " stage-off"}${selected === block.id ? " selected" : ""}${count > 0 ? " stage-bad" : ""}${run ? ` tone-${toneOf(run.status)}` : ""}`}
                data-testid={`stage-${block.id}`}
                data-enabled={on ? "true" : "false"}
                data-status={run?.status}
                aria-pressed={selected === block.id}
                onClick={() => onSelect(selected === block.id ? null : block.id)}
              >
                <span className="stage-title">
                  <span aria-hidden="true">{block.icon}</span> {block.title}
                  {count > 0 && <span className="badge tone-bad">문제 {count}</span>}
                </span>
                {run && (
                  <span className="stage-run small">
                    <span className={`badge tone-${toneOf(run.status)}`}>{statusLabel(run.status)}</span>
                    {run.iteration > 0 && <span className="badge tone-neutral">회차 {run.iteration + 1}</span>}
                    {run.status === "WAITING_HUMAN" && <strong> ◆ 승인 기다림</strong>}
                  </span>
                )}
                {blockSummary(stages, block.id, runnerTitle).map((line) => (
                  <span key={line} className="stage-line small">
                    {line}
                  </span>
                ))}
              </button>
            </li>
          );
        })}
      </ol>
      {loops.length > 0 && (
        <p className="stage-loops muted small" data-testid="stage-loops">
          ↺ {loops.join(" · ")}
        </p>
      )}
      {general.length > 0 && (
        <ul className="issue-list" data-testid="stage-general-issues">
          {general.map((issue, i) => (
            <li key={i}>{issueText(issue)}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** 캔버스 오른쪽 칸: 꺼진 블록 목록(누르면 켠다). */
export function OffBlocks({ stages, onChange, onSelect }: { stages: Stages; onChange: (next: Stages) => void; onSelect: (block: BlockId) => void }) {
  const off = BLOCKS.filter((b) => !isEnabled(stages, b.id));
  return (
    <section className="off-blocks" data-testid="off-blocks">
      <h2>꺼진 블록</h2>
      {off.length === 0 ? (
        <p className="muted small">모든 블록이 켜져 있습니다.</p>
      ) : (
        <ul className="plain-list">
          {off.map((block) => {
            const reason = enableBlocker(stages, block.id);
            return (
              <li key={block.id}>
                <button
                  type="button"
                  className="btn btn-small"
                  data-testid={`stage-enable-${block.id}`}
                  disabled={reason !== null}
                  title={reason ?? undefined}
                  onClick={() => {
                    onChange(setBlock(stages, block.id, true));
                    onSelect(block.id);
                  }}
                >
                  + {block.icon} {block.title} 켜기
                </button>
                {reason && <span className="muted small"> {reason}</span>}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function Toggle({
  id,
  label,
  checked,
  blocker,
  onChange,
}: {
  id: string;
  label: string;
  checked: boolean;
  blocker?: string | null;
  onChange: (next: boolean) => void;
}) {
  return (
    <div className="field">
      <label className="check" htmlFor={id}>
        <input id={id} type="checkbox" checked={checked} disabled={Boolean(blocker)} onChange={(e) => onChange(e.target.checked)} /> {label}
      </label>
      {blocker && <span className="muted small"> {blocker}</span>}
    </div>
  );
}

function NumberField({
  id,
  label,
  value,
  min,
  max,
  onChange,
  hint,
}: {
  id: string;
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (next: number) => void;
  hint?: string;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        min={min}
        max={max}
        value={value}
        onChange={(e) => {
          const n = Number(e.target.value);
          if (Number.isInteger(n)) onChange(Math.min(max, Math.max(min, n)));
        }}
      />
      {hint && <span className="muted small">{hint}</span>}
    </div>
  );
}

/** 노드 속성 스키마에서 칸 몇 개를 그린다(실행기·모델, 문서 언어, 추가 지시 등 노드 속성 폼과 같은 칸). */
function NodeFields({
  index,
  type,
  version,
  names,
  values,
  idPrefix,
  onChange,
}: {
  index: NodeTypeIndex;
  type: string;
  version: number;
  names: readonly string[];
  values: Record<string, unknown>;
  idPrefix: string;
  onChange: (values: FormValues) => void;
}) {
  const spec = index.get(typeKey(type, version));
  const parsed = spec ? parseFormSchema(spec.paramsSchema) : null;
  if (!parsed) return null;
  const picked = pickFields(parsed, names);
  const current = { ...defaultsOf(picked.schema), ...valuesFrom(picked.schema, values) };
  return <SchemaForm parsed={picked} values={current} errors={{}} idPrefix={idPrefix} onChange={onChange} />;
}

/** 고른 블록 설정: 켜기/끄기, 안의 작업, 블록 설정. */
export function StageSettings({
  block,
  stages,
  index,
  issues,
  onChange,
  onClose,
}: {
  block: BlockId;
  stages: Stages;
  index: NodeTypeIndex;
  issues: Issue[];
  onChange: (next: Stages) => void;
  onClose: () => void;
}) {
  const meta = BLOCKS.find((b) => b.id === block)!;
  const on = isEnabled(stages, block);
  const s = stages;
  const patch = <K extends keyof Stages>(key: K, value: Partial<Stages[K]>) => onChange({ ...s, [key]: { ...(s[key] as object), ...value } });
  const offReason = on ? disableBlocker(s, block) : enableBlocker(s, block);

  return (
    <section className="stage-settings" data-testid="stage-settings">
      <div className="row">
        <h2>
          <span aria-hidden="true">{meta.icon}</span> {meta.title}
        </h2>
        <span className="spacer" />
        <button type="button" className="link-button small" data-testid="stage-settings-close" onClick={onClose}>
          닫기
        </button>
      </div>
      {issues.length > 0 && (
        <ul className="issue-list">
          {issues.map((issue, i) => (
            <li key={i}>{issueText(issue)}</li>
          ))}
        </ul>
      )}
      {block !== "design" && (
        <Toggle
          id={`stage-on-${block}`}
          label={`${meta.title} 블록 켜기`}
          checked={on}
          blocker={offReason}
          onChange={(next) => onChange(setBlock(s, block, next))}
        />
      )}
      {on && block === "design" && (
        <>
          <Toggle
            id="stage-design-approval"
            label="사람 승인 받기(반려하면 다시 설계)"
            checked={s.design.approval}
            blocker={taskBlocker(s, "approval", !s.design.approval)}
            onChange={(approval) => patch("design", { approval })}
          />
          {s.design.approval && (
            <NumberField
              id="stage-design-loops"
              label="반려 뒤 다시 설계 최대"
              value={s.design.maxLoops}
              min={0}
              max={LOOP_MAX}
              hint="0이면 반려하면 멈춥니다"
              onChange={(maxLoops) => patch("design", { maxLoops })}
            />
          )}
          <h3>설정</h3>
          <NodeFields
            index={index}
            type="runner.select"
            version={1}
            names={["runner", "model"]}
            values={s.design}
            idPrefix="stage-design-runner"
            onChange={(v) => patch("design", { runner: v.runner as Runner, model: String(v.model ?? "") })}
          />
          <NodeFields
            index={index}
            type="ai.design"
            version={5}
            names={["language", "extraInstructions"]}
            values={s.design}
            idPrefix="stage-design"
            onChange={(v) => patch("design", { language: v.language as Stages["design"]["language"], extraInstructions: String(v.extraInstructions ?? "") })}
          />
          <SkillPickerField title="스킬" stage="design" value={s.design.skills} onChange={(skills) => patch("design", { skills })} idPrefix="stage-design" />
        </>
      )}
      {on && block === "implement" && (
        <>
          <Toggle id="stage-impl-review" label="AI 코드 리뷰(지적하면 다시 구현)" checked={s.implement.review} onChange={(review) => patch("implement", { review })} />
          {s.implement.review && (
            <>
              <div className="field">
                <label htmlFor="stage-impl-blockon">리뷰 기준</label>
                <select
                  id="stage-impl-blockon"
                  value={s.implement.reviewBlockOn}
                  onChange={(e) => patch("implement", { reviewBlockOn: e.target.value as Stages["implement"]["reviewBlockOn"] })}
                >
                  <option value="blocker">큰 문제만 고치게</option>
                  <option value="major">중요한 문제도 고치게</option>
                </select>
              </div>
              <NumberField
                id="stage-impl-loops"
                label="리뷰 지적 뒤 다시 구현 최대"
                value={s.implement.maxLoops}
                min={0}
                max={LOOP_MAX}
                onChange={(maxLoops) => patch("implement", { maxLoops })}
              />
            </>
          )}
          <h3>설정</h3>
          <NodeFields
            index={index}
            type="runner.select"
            version={1}
            names={["runner", "model"]}
            values={s.implement}
            idPrefix="stage-impl-runner"
            onChange={(v) => patch("implement", { runner: v.runner as Runner, model: String(v.model ?? "") })}
          />
          <NodeFields
            index={index}
            type="ai.implement"
            version={3}
            names={["maxTurns", "extraInstructions"]}
            values={s.implement}
            idPrefix="stage-impl"
            onChange={(v) =>
              patch("implement", {
                maxTurns: typeof v.maxTurns === "number" ? v.maxTurns : s.implement.maxTurns,
                extraInstructions: String(v.extraInstructions ?? ""),
              })
            }
          />
          <SkillPickerField title="스킬" stage="implement" value={s.implement.skills} onChange={(skills) => patch("implement", { skills })} idPrefix="stage-impl" />
        </>
      )}
      {on && block === "test" && (
        <>
          <p className="small">레포의 검사 명령(테스트·린트)을 샌드박스에서 돌립니다. 검사 명령은 레포 화면의 검사 설정에서 정합니다.</p>
          <NumberField
            id="stage-test-loops"
            label="실패 뒤 다시 구현 최대"
            value={s.test.maxLoops}
            min={0}
            max={LOOP_MAX}
            onChange={(maxLoops) => patch("test", { maxLoops })}
          />
        </>
      )}
      {on && block === "pr" && (
        <>
          <p className="small">{s.implement.enabled ? "구현한 변경으로 코드 PR을 엽니다." : "설계 문서를 PR로 엽니다(설계 승인 뒤)."}</p>
          <Toggle id="stage-pr-draft" label="초안 PR로 열기" checked={s.pr.draft} onChange={(draft) => patch("pr", { draft })} />
          <div className="field">
            <label htmlFor="stage-pr-doc">설계 문서 경로(비우면 기본)</label>
            <input
              id="stage-pr-doc"
              value={s.pr.docPath ?? ""}
              maxLength={200}
              placeholder={s.implement.enabled ? "문서 없음" : "docs/agent/issue-{number}.md"}
              onChange={(e) => patch("pr", { docPath: e.target.value === "" ? null : e.target.value })}
            />
          </div>
          <Toggle
            id="stage-pr-ci"
            label="GitHub CI 기다리기(실패하면 다시 구현)"
            checked={s.pr.waitCi}
            blocker={s.pr.waitCi ? null : taskBlocker(s, "waitCi", true)}
            onChange={(waitCi) => patch("pr", { waitCi })}
          />
          <Toggle
            id="stage-pr-feedback"
            label="PR 리뷰 반영(지적하면 다시 구현)"
            checked={s.pr.prFeedback}
            blocker={s.pr.prFeedback ? null : taskBlocker(s, "prFeedback", true)}
            onChange={(prFeedback) => patch("pr", { prFeedback })}
          />
          {(s.pr.waitCi || s.pr.prFeedback) && (
            <NumberField
              id="stage-pr-loops"
              label="CI 실패·리뷰 지적 뒤 다시 구현 최대"
              value={s.pr.maxLoops}
              min={0}
              max={LOOP_MAX}
              onChange={(maxLoops) => patch("pr", { maxLoops })}
            />
          )}
          {s.pr.waitCi && (
            <NumberField
              id="stage-pr-ci-timeout"
              label="CI 제한 시간(분)"
              value={s.pr.ciTimeoutMinutes}
              min={5}
              max={360}
              onChange={(ciTimeoutMinutes) => patch("pr", { ciTimeoutMinutes })}
            />
          )}
          {s.pr.prFeedback && (
            <NumberField
              id="stage-pr-feedback-timeout"
              label="리뷰 기다리는 시간(시간)"
              value={s.pr.feedbackTimeoutHours}
              min={1}
              max={168}
              onChange={(feedbackTimeoutHours) => patch("pr", { feedbackTimeoutHours })}
            />
          )}
        </>
      )}
      {on && block === "merge" && (
        <>
          <p className="small">사람이 승인하면 PR을 병합합니다.</p>
          <div className="field">
            <label htmlFor="stage-merge-method">병합 방식</label>
            <select id="stage-merge-method" value={s.merge.method} onChange={(e) => patch("merge", { method: e.target.value as Stages["merge"]["method"] })}>
              <option value="merge">merge</option>
              <option value="squash">squash</option>
              <option value="rebase">rebase</option>
            </select>
          </div>
        </>
      )}
    </section>
  );
}
