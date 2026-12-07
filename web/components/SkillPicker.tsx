"use client";

import { GuardedLink } from "@/components/AppShell";
import { ErrorBox } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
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
  sourceText,
  STAGE_LABELS,
  usable,
} from "@/lib/skills";
import type { Skill, SkillStage } from "@/lib/types";

/** 그 단계 스킬 목록(꺼진 것 포함, 내장이 맨 앞). */
export function useSkills(stage: SkillStage | null) {
  const api = useApi();
  const path = stage ? `/api/skills?stage=${stage}` : "/api/skills";
  return useLoad(path, () => api.get<{ skills: Skill[] }>(path));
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
