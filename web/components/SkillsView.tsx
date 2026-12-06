"use client";

import { useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox, Notice } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { SkillAddDialog } from "@/components/SkillAddDialog";
import { SkippedList } from "@/components/SkillContent";
import { useSkills } from "@/components/SkillPicker";
import { ApiError } from "@/lib/api";
import { kindLabel, shortSha, skillErrorText, STAGE_LABELS } from "@/lib/skills";
import type { SaveResult, Skill, SkillDetail } from "@/lib/types";

/** 스킬 목록: 켜기·끄기와 추가 창. 이름·설명은 텍스트로만. */
export function SkillsView() {
  const api = useApi();
  const skills = useSkills(null);
  const [adding, setAdding] = useState(false);
  const [saved, setSaved] = useState<SaveResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const toggle = async (skill: Skill) => {
    setBusy(skill.id);
    setError(null);
    try {
      const next = await api.patch<SkillDetail>(`/api/skills/${encodeURIComponent(skill.id)}`, {
        version: skill.version,
        enabled: !skill.enabled,
      });
      skills.setData((current) =>
        current ? { skills: current.skills.map((s) => (s.id === next.id ? { ...s, ...next, files: undefined } : s)) } : current,
      );
    } catch (err) {
      setError(err instanceof ApiError && err.code === "SKILL_VERSION_CONFLICT" ? "다른 곳에서 먼저 고쳤습니다. 목록을 새로 불러왔으니 다시 하세요" : skillErrorText(err));
      skills.reload();
    } finally {
      setBusy(null);
    }
  };

  const list = skills.data?.skills ?? [];

  return (
    <main>
      <div className="page-head">
        <h1>스킬</h1>
        <button type="button" className="btn btn-primary" onClick={() => setAdding(true)}>
          + 스킬 추가
        </button>
      </div>
      <p className="muted small">설계 모델에게 붙이는 지침(마크다운 글)입니다. 지금은 설계 단계에만 씁니다.</p>
      {saved && (
        <Notice tone="ok">
          <span>
            {saved.updated ? "스킬을 새 내용으로 바꿨습니다" : "스킬을 추가했습니다"}:{" "}
            <GuardedLink href={`/design/skills/detail/?id=${encodeURIComponent(saved.skill.id)}`}>{saved.skill.name}</GuardedLink>
          </span>
          <SkippedList skipped={saved.skipped} />
        </Notice>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
      <ErrorBox error={skills.error} onRetry={skills.reload} />
      {skills.loading && !skills.data && <p className="muted">불러오는 중…</p>}
      {list.length > 0 && (
        <table className="table skill-table" data-testid="skill-table">
          <thead>
            <tr>
              <th>이름</th>
              <th>출처</th>
              <th>라이선스</th>
              <th>커밋</th>
              <th>단계</th>
              <th>상태</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {list.map((skill) => {
              const updatable = skill.sourceKind === "GITHUB" || skill.sourceKind === "MARKETPLACE";
              const detail = `/design/skills/detail/?id=${encodeURIComponent(skill.id)}`;
              return (
                <tr key={skill.id} data-skill={skill.id} className={skill.enabled ? undefined : "row-off"}>
                  <td>
                    <GuardedLink href={detail}>{skill.name}</GuardedLink>
                    {skill.description && <div className="muted small clamp">{skill.description}</div>}
                  </td>
                  <td>
                    {kindLabel(skill.sourceKind)}
                    {skill.source.repo && <div className="muted small">{skill.source.repo}</div>}
                  </td>
                  <td>{skill.license ?? <span className="warn-text">없음 ⚠</span>}</td>
                  <td>
                    <code>{shortSha(skill.source.commitSha)}</code>
                  </td>
                  <td>{skill.stages.map((s) => STAGE_LABELS[s] ?? s).join(", ")}</td>
                  <td>
                    {skill.builtin ? (
                      <span className="muted">늘 켜짐</span>
                    ) : (
                      <label className="check-label">
                        <input type="checkbox" checked={skill.enabled} disabled={busy === skill.id} onChange={() => void toggle(skill)} aria-label={`${skill.name} 켜기`} />
                        <span>{skill.enabled ? "켜짐" : "꺼짐"}</span>
                      </label>
                    )}
                  </td>
                  <td>
                    <GuardedLink href={detail} className="btn btn-small">
                      {updatable ? "업데이트 확인" : "미리 보기"}
                    </GuardedLink>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {adding && (
        <SkillAddDialog
          onClose={() => setAdding(false)}
          onSaved={(result) => {
            setAdding(false);
            setSaved(result);
            skills.reload();
          }}
        />
      )}
    </main>
  );
}
