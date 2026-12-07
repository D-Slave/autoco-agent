"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox, Notice } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { DiffList, SkillFiles, SkippedList } from "@/components/SkillContent";
import { ApiError } from "@/lib/api";
import { formatBytes, safeHttpsUrl } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import { isExternal, kindLabel, receivedAt, shortSha, skillErrorText, STAGE_LABELS, TRUST_STAGES } from "@/lib/skills";
import type { CheckUpdateResponse, SaveResult, SkillDetail, SkillStage } from "@/lib/types";

/** 신뢰를 켤 때 보이는 경고(쓰기·명령 실행 단계). */
export function trustWarning(stage: SkillStage): string {
  return `${STAGE_LABELS[stage]} 단계는 코드를 고치고 명령을 실행합니다. 이 스킬 내용이 그 모델의 지시문이 됩니다. 내용을 다 읽고 믿을 수 있을 때만 켜세요. 켤까요?`;
}

type Banner = { tone: "ok" | "warn" | "bad"; text: string } | null;

/** 스킬 상세: 출처·라이선스·해시·전체 내용(텍스트), 켜기·끄기, 지우기, 업데이트 확인. */
export function SkillDetailView({ id }: { id: string | null }) {
  const api = useApi();
  const path = id ? `/api/skills/${encodeURIComponent(id)}` : null;
  const skill = useLoad<SkillDetail>(path, () => api.get<SkillDetail>(path as string));

  if (!id) return <Notice tone="warn">스킬 id가 없습니다.</Notice>;
  if (skill.error) {
    const notFound = skill.error instanceof ApiError && skill.error.code === "SKILL_NOT_FOUND";
    return (
      <main>
        {notFound ? <Notice tone="warn">스킬이 없습니다(지워졌을 수 있습니다).</Notice> : <ErrorBox error={skill.error} onRetry={skill.reload} />}
        <GuardedLink href="/design/skills/">← 스킬 목록</GuardedLink>
      </main>
    );
  }
  if (!skill.data) return <p className="muted">불러오는 중…</p>;
  return <Detail skill={skill.data} onChange={(next) => skill.setData(() => next)} />;
}

function Detail({ skill, onChange }: { skill: SkillDetail; onChange: (next: SkillDetail) => void }) {
  const api = useApi();
  const router = useRouter();
  const [banner, setBanner] = useState<Banner>(null);
  const [busy, setBusy] = useState(false);
  const [check, setCheck] = useState<CheckUpdateResponse | null>(null);
  const [saved, setSaved] = useState<SaveResult | null>(null);
  const base = `/api/skills/${encodeURIComponent(skill.id)}`;
  const updatable = skill.sourceKind === "GITHUB" || skill.sourceKind === "MARKETPLACE";
  const url = safeHttpsUrl(skill.source.url);

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setBanner(null);
    try {
      await work();
    } catch (err) {
      if (err instanceof ApiError && err.code === "SKILL_VERSION_CONFLICT") {
        setBanner({ tone: "warn", text: "다른 곳에서 먼저 고쳤습니다. 새로 불러왔으니 다시 하세요" });
        onChange(await api.get<SkillDetail>(base));
      } else {
        setBanner({ tone: "bad", text: skillErrorText(err) });
      }
    } finally {
      setBusy(false);
    }
  };

  const toggle = () =>
    run(async () => {
      onChange(await api.patch<SkillDetail>(base, { version: skill.version, enabled: !skill.enabled }));
    });

  const setTrust = (stage: SkillStage, on: boolean) => {
    if (on && !window.confirm(trustWarning(stage))) return;
    const next = on ? [...skill.trustedStages.filter((s) => s !== stage), stage] : skill.trustedStages.filter((s) => s !== stage);
    void run(async () => {
      onChange(await api.patch<SkillDetail>(base, { version: skill.version, trustedStages: next }));
      setBanner({ tone: "ok", text: on ? `${STAGE_LABELS[stage]} 단계 신뢰를 켰습니다.` : `${STAGE_LABELS[stage]} 단계 신뢰를 껐습니다.` });
    });
  };

  const remove = () => {
    if (!window.confirm("이 스킬을 지울까요? 지난 실행에 고정한 사본은 남습니다.")) return;
    void run(async () => {
      await api.delete(base);
      router.push("/design/skills/");
    });
  };

  const checkUpdate = () =>
    run(async () => {
      setSaved(null);
      setCheck(await api.post<CheckUpdateResponse>(`${base}/check-update`));
    });

  const applyUpdate = (latest: CheckUpdateResponse["latest"]) =>
    run(async () => {
      try {
        const result = await api.post<SaveResult>(`${base}/update`, { commitSha: latest.commitSha, contentHash: latest.contentHash });
        setCheck(null);
        setSaved(result);
        onChange(result.skill);
        setBanner({ tone: "ok", text: "새 내용으로 업데이트했습니다." });
      } catch (err) {
        if (err instanceof ApiError && err.code === "SKILL_CONTENT_CHANGED") setCheck(null);
        throw err;
      }
    });

  const reimport = () =>
    run(async () => {
      const result = await api.post<SaveResult>("/api/skills/local/import", { name: skill.source.name, stages: skill.stages });
      setSaved(result);
      onChange(result.skill);
      setBanner({ tone: "ok", text: "다시 가져왔습니다." });
    });

  return (
    <main data-testid="skill-detail">
      <GuardedLink href="/design/skills/" className="small">
        ← 스킬 목록
      </GuardedLink>
      <div className="page-head">
        <h1>{skill.name}</h1>
        {skill.builtin ? (
          <span className="badge tone-neutral">내장</span>
        ) : (
          <span className={skill.enabled ? "badge tone-ok" : "badge tone-muted"}>{skill.enabled ? "켜짐" : "꺼짐"}</span>
        )}
      </div>
      {skill.description && <p>{skill.description}</p>}
      {banner && <Notice tone={banner.tone}>{banner.text}</Notice>}
      {saved && <SkippedList skipped={saved.skipped} />}

      <section className="card">
        <dl className="meta">
          <dt>출처</dt>
          <dd>
            {kindLabel(skill.sourceKind)}
            {skill.source.marketplace && <span> · {skill.source.marketplace}</span>}
            {skill.source.plugin && <span> · 플러그인 {skill.source.plugin}</span>}
            {skill.source.name && skill.sourceKind === "LOCAL_CLAUDE" && <span> · {skill.source.name}</span>}
          </dd>
          {skill.source.repo && (
            <>
              <dt>레포·경로</dt>
              <dd>
                {url ? (
                  <a href={url} target="_blank" rel="noopener noreferrer">
                    {skill.source.repo}
                  </a>
                ) : (
                  skill.source.repo
                )}{" "}
                <code>{skill.source.path}</code>
              </dd>
              <dt>커밋</dt>
              <dd>
                <code title={skill.source.commitSha}>{shortSha(skill.source.commitSha)}</code>
                {skill.source.ref && <span className="muted"> (ref {skill.source.ref})</span>}
              </dd>
            </>
          )}
          {!skill.builtin && (
            <>
              <dt>받은 시각</dt>
              <dd>{receivedAt(skill)}</dd>
            </>
          )}
          <dt>라이선스</dt>
          <dd>{skill.license ?? <span className="warn-text">없음 ⚠ — 쓰기 전에 사용 조건을 확인하세요</span>}</dd>
          <dt>내용 해시</dt>
          <dd>
            <code className="hash">{skill.contentHash}</code>
          </dd>
          <dt>크기</dt>
          <dd>
            {skill.fileCount}개 파일 · {formatBytes(skill.totalSize)}
          </dd>
          <dt>쓸 수 있는 단계</dt>
          <dd>{skill.stages.map((s) => STAGE_LABELS[s] ?? s).join(", ")}</dd>
        </dl>
        {!skill.builtin && (
          <div className="row wrap">
            <button type="button" className="btn" disabled={busy} onClick={() => void toggle()}>
              {skill.enabled ? "끄기" : "켜기"}
            </button>
            {updatable && (
              <button type="button" className="btn" disabled={busy} onClick={() => void checkUpdate()}>
                업데이트 확인
              </button>
            )}
            {skill.sourceKind === "LOCAL_CLAUDE" && skill.source.name && (
              <button type="button" className="btn" disabled={busy} onClick={() => void reimport()}>
                다시 가져오기
              </button>
            )}
            <span className="spacer" />
            <button type="button" className="btn btn-danger" disabled={busy} onClick={remove}>
              지우기
            </button>
          </div>
        )}
        {skill.builtin && <p className="muted small">내장 스킬은 출력 형식을 맡아 늘 맨 앞에 들어가며 고치거나 지울 수 없습니다.</p>}
      </section>

      {!skill.builtin && <TrustSection skill={skill} busy={busy} onSet={setTrust} />}

      {check && (
        <section className="card" data-testid="update-check">
          <h2>업데이트 확인</h2>
          {!check.changed ? (
            <p>바뀐 내용이 없습니다(최신 커밋 {shortSha(check.latest.commitSha)}).</p>
          ) : (
            <>
              <p>
                <code>{shortSha(check.current.commitSha)}</code> → <code>{shortSha(check.latest.commitSha)}</code>. 바뀐 줄을 확인하고 업데이트하세요. 업데이트하면 신뢰 확인은
                다시 꺼집니다.
              </p>
              <DiffList diff={check.diff} />
              <SkippedList skipped={check.latest.skipped} />
              <div className="row end">
                <button type="button" className="btn" onClick={() => setCheck(null)} disabled={busy}>
                  그대로 두기
                </button>
                <button type="button" className="btn btn-primary" onClick={() => void applyUpdate(check.latest)} disabled={busy}>
                  업데이트
                </button>
              </div>
            </>
          )}
        </section>
      )}

      <section>
        <h2>파일</h2>
        <SkillFiles files={skill.files} />
      </section>
    </main>
  );
}

/** 단계별 신뢰 켜기(설계 P1 5.2): 외부 스킬을 구현·테스트 단계에 쓰려면 켜야 한다. */
function TrustSection({ skill, busy, onSet }: { skill: SkillDetail; busy: boolean; onSet: (stage: SkillStage, on: boolean) => void }) {
  const stages = TRUST_STAGES.filter((s) => skill.stages.includes(s));
  if (stages.length === 0) return null;
  return (
    <section className="card" data-testid="trust-section">
      <h2>신뢰</h2>
      {isExternal(skill) ? (
        <>
          <p className="small">
            이 스킬은 내가 직접 쓰지 않은 외부 스킬입니다. 코드를 고치고 명령을 실행하는 단계에 쓰려면 단계마다 신뢰를 켜야 합니다. 업데이트하면 신뢰는 다시 꺼집니다.
          </p>
          {stages.map((stage) => {
            const on = skill.trustedStages.includes(stage);
            return (
              <label key={stage} className="check-label" data-stage={stage}>
                <input type="checkbox" checked={on} disabled={busy} onChange={(e) => onSet(stage, e.target.checked)} />
                <span>{STAGE_LABELS[stage]} 단계에 써도 됩니다</span>
              </label>
            );
          })}
        </>
      ) : (
        <p className="muted small">직접 올린 스킬이라 신뢰 확인 없이 {stages.map((s) => STAGE_LABELS[s]).join("·")} 단계에 쓸 수 있습니다.</p>
      )}
    </section>
  );
}
