"use client";

import { useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { SkillAddDialog } from "@/components/SkillAddDialog";
import { formatBytes } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import {
  addSkill,
  describeSelection,
  MAX_RUN_SKILL_BYTES,
  MAX_SKILLS,
  moveSkill,
  needsTrust,
  removeSkill,
  SKILL_REASON_TEXT,
  sourceText,
  STAGE_LABELS,
  stageProblem,
  usable,
} from "@/lib/skills";
import type { Skill, SkillStage } from "@/lib/types";

/** 그 단계 스킬 목록(꺼진 것 포함, 내장이 맨 앞). `needed`가 거짓이면 묻지 않는다. */
export function useSkills(stage: SkillStage | null, needed = true) {
  const api = useApi();
  const path = stage ? `/api/skills?stage=${stage}` : "/api/skills";
  return useLoad(needed ? path : null, () => api.get<{ skills: Skill[] }>(path));
}

/**
 * 스킬 노드의 스킬 하나 고르기(설계 P4 2장). 단계는 이 줄에 이은 AI 작업 노드가 정하므로, 고른 스킬을
 * 그 노드들의 단계마다 쓸 수 있는지 아래에 보인다(저장 검사와 같은 규칙). 내장 스킬은 노드가 늘 붙여서 목록에 없다.
 */
export function SingleSkillField({
  title,
  description,
  value,
  onChange,
  idPrefix,
  stages,
}: {
  title: string;
  description?: string;
  value: string[];
  onChange: (next: string[]) => void;
  idPrefix: string;
  /** 이 줄에 이은 AI 작업 노드의 단계(중복 없음) */
  stages: SkillStage[];
}) {
  const skills = useSkills(null);
  const [adding, setAdding] = useState(false);
  const list = (skills.data?.skills ?? []).filter((s) => !s.builtin);
  const chosenId = value[0] ?? "";
  const chosen = list.find((s) => s.id === chosenId);
  const id = `${idPrefix}-select`;
  return (
    <div className="field skill-field" data-field={idPrefix}>
      <label htmlFor={id}>{title}</label>
      {description && <p className="help">{description}</p>}
      <ErrorBox error={skills.error} onRetry={skills.reload} />
      {skills.data ? (
        <>
          <div className="row">
            <select id={id} className="grow" value={chosenId} onChange={(e) => onChange(e.target.value ? [e.target.value] : [])}>
              <option value="">스킬을 고르세요</option>
              {chosenId && !chosen && <option value={chosenId}>없는 스킬({chosenId.slice(0, 8)})</option>}
              {list.map((skill) => (
                <option key={skill.id} value={skill.id}>
                  {skill.name} · {skill.stages.map((s) => STAGE_LABELS[s]).join("·")}
                  {skill.enabled ? "" : " (꺼짐)"}
                </option>
              ))}
            </select>
            <button type="button" className="btn btn-small" onClick={() => setAdding(true)} data-testid={`${idPrefix}-add`}>
              스킬 추가
            </button>
          </div>
          {chosen && <p className="muted small">{sourceText(chosen)}</p>}
          {list.length === 0 && (
            <p className="muted small">
              내 스킬이 없습니다. <strong>스킬 추가</strong>로 공식 스킬 저장소·GitHub·내 Claude 스킬에서 들여오거나,{" "}
              <GuardedLink href="/design/skills/">스킬</GuardedLink> 화면에서 관리하세요.
            </p>
          )}
          {adding && (
            <SkillAddDialog
              initialTab="marketplace"
              stages={stages.length > 0 ? stages : ["design"]}
              onClose={() => setAdding(false)}
              onSaved={(result) => {
                setAdding(false);
                skills.reload();
                onChange([result.skill.id]);
              }}
            />
          )}
          {chosenId && stages.length > 0 && (
            <ul className="skill-stage-checks small" data-testid={`${idPrefix}-stages`}>
              {stages.map((stage) => {
                const problem = stageProblem(chosen, stage);
                return (
                  <li key={stage} className={problem ? "warn-text" : "ok-text"} data-stage={stage} data-ok={problem ? "false" : "true"}>
                    {STAGE_LABELS[stage]}: {problem ? SKILL_REASON_TEXT[problem] : "쓸 수 있음"}
                  </li>
                );
              })}
            </ul>
          )}
          {stages.length === 0 && <p className="muted small">이 줄을 AI 작업 노드의 실행기 입력에 이으면 그 노드가 이 스킬을 붙입니다.</p>}
        </>
      ) : (
        !skills.error && <p className="muted small">불러오는 중…</p>
      )}
    </div>
  );
}

/**
 * 스킬 다중 선택·순서 바꾸기. 내장 스킬은 늘 맨 앞이라 고를 수 없게 표시만 한다.
 * 이름·설명은 신뢰하지 않는 글이라 텍스트로만 그린다.
 */
export function SkillPicker({
  skills,
  value,
  onChange,
  stage,
  maxItems = MAX_SKILLS,
  disabled = false,
  idPrefix,
}: {
  skills: Skill[];
  value: string[];
  onChange: (next: string[]) => void;
  stage: SkillStage;
  maxItems?: number;
  disabled?: boolean;
  idPrefix: string;
}) {
  const builtins = skills.filter((s) => s.builtin && s.stages.includes(stage));
  const selection = describeSelection(value, skills, stage);
  const chosenIds = new Set(value);
  const available = skills.filter((s) => usable(s, stage) && !chosenIds.has(s.id));
  // 쓰기 단계(구현·테스트)의 외부 스킬은 스킬 상세에서 그 단계를 신뢰해야 고를 수 있다
  const untrusted = skills.filter((s) => s.enabled && !s.builtin && s.stages.includes(stage) && needsTrust(s, stage));
  const full = value.length >= maxItems;

  return (
    <div className="skill-picker" data-testid={`${idPrefix}-skill-picker`}>
      <ol className="skill-chosen" aria-label="고른 스킬(이 순서로 붙습니다)">
        {builtins.map((skill) => (
          <li key={skill.id} className="skill-row skill-fixed" data-skill={skill.id} data-builtin="true">
            <span className="skill-name">{skill.name}</span>
            <span className="badge tone-neutral">내장 · 늘 들어감</span>
          </li>
        ))}
        {value.map((id, index) => {
          const skill = selection.chosen.find((s) => s.id === id);
          return (
            <li key={id} className={skill ? "skill-row" : "skill-row skill-missing"} data-skill={id}>
              <span className="skill-name">{skill ? skill.name : `쓸 수 없는 스킬(${id.slice(0, 8)})`}</span>
              {skill ? (
                <span className="muted small">{sourceText(skill)}</span>
              ) : (
                <span className="badge tone-warn">{untrusted.some((s) => s.id === id) ? "신뢰 확인 필요" : "지워졌거나 꺼짐"}</span>
              )}
              <span className="spacer" />
              <button
                type="button"
                className="btn btn-small"
                aria-label={`${skill?.name ?? id} 위로`}
                disabled={disabled || index === 0}
                onClick={() => onChange(moveSkill(value, index, -1))}
              >
                ↑
              </button>
              <button
                type="button"
                className="btn btn-small"
                aria-label={`${skill?.name ?? id} 아래로`}
                disabled={disabled || index === value.length - 1}
                onClick={() => onChange(moveSkill(value, index, 1))}
              >
                ↓
              </button>
              <button
                type="button"
                className="btn btn-small"
                aria-label={`${skill?.name ?? id} 빼기`}
                disabled={disabled}
                onClick={() => onChange(removeSkill(value, id))}
              >
                빼기
              </button>
            </li>
          );
        })}
      </ol>

      {available.length > 0 ? (
        <div className="skill-available">
          <p className="muted small">
            더할 수 있는 스킬({STAGE_LABELS[stage]} 단계, 켜진 것){full ? ` · 최대 ${maxItems}개까지 고를 수 있습니다` : ""}
          </p>
          <ul>
            {available.map((skill) => (
              <li key={skill.id} className="skill-row" data-skill={skill.id}>
                <span className="skill-name">{skill.name}</span>
                <span className="muted small">{sourceText(skill)}</span>
                {skill.license === null && <span className="badge tone-warn">라이선스 없음</span>}
                <span className="spacer" />
                <button
                  type="button"
                  className="btn btn-small"
                  aria-label={`${skill.name} 더하기`}
                  disabled={disabled || full}
                  onClick={() => onChange(addSkill(value, skill.id).slice(0, maxItems))}
                >
                  더하기
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        value.length === 0 && (
          <p className="muted small">
            더할 스킬이 없습니다. <GuardedLink href="/design/skills/">스킬</GuardedLink>에서 들여오세요.
          </p>
        )
      )}

      {untrusted.length > 0 && (
        <p className="muted small" data-testid="untrusted-skills">
          {STAGE_LABELS[stage]} 단계를 신뢰하지 않은 외부 스킬 {untrusted.length}개는 고를 수 없습니다:{" "}
          {untrusted.map((s, i) => (
            <span key={s.id}>
              {i > 0 && ", "}
              <GuardedLink href={`/design/skills/detail/?id=${encodeURIComponent(s.id)}`}>{s.name}</GuardedLink>
            </span>
          ))}
          . 스킬 상세에서 신뢰를 켜세요.
        </p>
      )}

      <SelectionSummary skills={skills} value={value} stage={stage} />
    </div>
  );
}

/** 고른 스킬 합계 크기·라이선스 없음·외부 스킬 안내. */
export function SelectionSummary({ skills, value, stage }: { skills: Skill[]; value: string[]; stage: SkillStage }) {
  const selection = describeSelection(value, skills, stage);
  if (value.length === 0) return null;
  return (
    <div className="skill-summary small" data-testid="skill-summary">
      <p>
        추가 스킬 {selection.chosen.length}개 · 합계 {formatBytes(selection.totalSize)}
        {selection.totalSize > MAX_RUN_SKILL_BYTES && <span className="field-error"> (실행 한 번 상한 256KB를 넘습니다)</span>}
      </p>
      {selection.missing.length > 0 && <p className="field-error">쓸 수 없는 스킬 {selection.missing.length}개를 빼야 시작할 수 있습니다.</p>}
      {selection.noLicense.length > 0 && (
        <p className="warn-text">라이선스 없음: {selection.noLicense.map((s) => s.name).join(", ")}</p>
      )}
      {selection.external.length > 0 && (
        <p className="muted">외부 스킬은 모델 지시문이 됩니다. 내용을 미리 보고 쓰세요(설계는 읽기 전용이고 결과는 사람이 승인합니다).</p>
      )}
    </div>
  );
}

/** 목록을 직접 불러오는 스킬 칸(흐름 편집·기본값). */
export function SkillPickerField({
  title,
  description,
  stage,
  maxItems,
  value,
  onChange,
  idPrefix,
}: {
  title: string;
  description?: string;
  stage: SkillStage;
  maxItems?: number;
  value: string[];
  onChange: (next: string[]) => void;
  idPrefix: string;
}) {
  const skills = useSkills(stage);
  return (
    <fieldset className="field skill-field" data-field={idPrefix}>
      <legend>{title}</legend>
      {description && <p className="help">{description}</p>}
      <ErrorBox error={skills.error} onRetry={skills.reload} />
      {skills.data ? (
        <SkillPicker skills={skills.data.skills} value={value} onChange={onChange} stage={stage} maxItems={maxItems} idPrefix={idPrefix} />
      ) : (
        !skills.error && <p className="muted small">불러오는 중…</p>
      )}
    </fieldset>
  );
}

/**
 * AI 작업 노드 속성의 "이 노드에 붙은 스킬"(실행기 줄의 스킬 노드를 모아 보인다).
 * 붙이기는 이 노드의 실행기 입력 앞에 스킬 노드를 끼우고, 빼기는 그 스킬 노드를 지우고 앞뒤를 다시 잇는다.
 * 그래프를 바꾸는 일은 부모가 `onAttach`·`onDetach`로 하고, 못 하면 이유 글을 돌려준다.
 */
export function ChainSkillsField({
  stage,
  attached,
  hasRunner,
  idPrefix,
  onAttach,
  onDetach,
}: {
  stage: SkillStage;
  /** 줄의 스킬(실행기 쪽부터, 같은 스킬은 처음 것만) */
  attached: { skillId: string; nodeId: string }[];
  /** 실행기 입력이 이어져 있는지 */
  hasRunner: boolean;
  idPrefix: string;
  onAttach: (skillId: string) => string | null;
  onDetach: (skillNodeId: string) => string | null;
}) {
  const skills = useSkills(null);
  const [choice, setChoice] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const list = skills.data?.skills ?? [];
  const byId = new Map(list.map((s) => [s.id, s]));
  const attachedIds = new Set(attached.map((a) => a.skillId));
  const available = list.filter((s) => usable(s, stage) && !attachedIds.has(s.id));
  const attach = (skillId: string) => {
    const reason = onAttach(skillId);
    setProblem(reason);
    if (reason === null) setChoice("");
  };
  const id = `${idPrefix}-select`;
  return (
    <fieldset className="field skill-field" data-testid="chain-skills">
      <legend>이 노드에 붙은 스킬</legend>
      <ErrorBox error={skills.error} onRetry={skills.reload} />
      {attached.length > 0 ? (
        <ol className="skill-chosen">
          {attached.map(({ skillId, nodeId }) => {
            const skill = byId.get(skillId);
            const reason = skills.data ? stageProblem(skill, stage) : null;
            return (
              <li key={`${nodeId}:${skillId}`} className={reason ? "skill-row skill-missing" : "skill-row"} data-skill={skillId}>
                <span className="skill-name">{skill ? skill.name : `스킬(${skillId.slice(0, 8)})`}</span>
                {reason && <span className="badge tone-warn">{SKILL_REASON_TEXT[reason]}</span>}
                <span className="spacer" />
                <button
                  type="button"
                  className="btn btn-small"
                  aria-label={`${skill?.name ?? skillId} 빼기`}
                  data-testid="chain-skill-detach"
                  onClick={() => setProblem(onDetach(nodeId))}
                >
                  빼기
                </button>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="muted small">붙은 스킬이 없습니다. 내장 스킬만 붙습니다.</p>
      )}
      {!hasRunner ? (
        <p className="muted small">실행기 입력을 먼저 이으면 여기서 스킬을 붙일 수 있습니다.</p>
      ) : skills.data ? (
        <>
          {available.length > 0 ? (
            <div className="row">
              <label htmlFor={id} className="sr-only">
                붙일 스킬
              </label>
              <select id={id} className="grow" value={choice} onChange={(e) => setChoice(e.target.value)}>
                <option value="">스킬 고르기</option>
                {available.map((skill) => (
                  <option key={skill.id} value={skill.id}>
                    {skill.name}
                  </option>
                ))}
              </select>
              <button type="button" className="btn btn-small" disabled={!choice} data-testid="chain-skill-attach" onClick={() => attach(choice)}>
                + 붙이기
              </button>
            </div>
          ) : (
            <p className="muted small" data-testid="chain-skills-empty">
              {STAGE_LABELS[stage]} 단계에 쓸 수 있는 스킬이 {attached.length > 0 ? "더 " : ""}없습니다.{" "}
              <GuardedLink href="/design/skills/">스킬 화면</GuardedLink>에서 켜거나 신뢰를 확인하세요.
            </p>
          )}
          <button type="button" className="link-button small" onClick={() => setAdding(true)} data-testid="chain-skill-add">
            새 스킬 들여오기
          </button>
          {adding && (
            <SkillAddDialog
              initialTab="marketplace"
              stages={[stage]}
              onClose={() => setAdding(false)}
              onSaved={(result) => {
                setAdding(false);
                skills.reload();
                if (usable(result.skill, stage)) attach(result.skill.id);
              }}
            />
          )}
        </>
      ) : (
        !skills.error && <p className="muted small">불러오는 중…</p>
      )}
      {problem && (
        <p className="warn-text small" role="alert">
          {problem}
        </p>
      )}
    </fieldset>
  );
}
