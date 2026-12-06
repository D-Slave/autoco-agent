"use client";

import { formatBytes, safeHttpsUrl } from "@/lib/format";
import { shortSha, skipReasonText } from "@/lib/skills";
import type { FileDiff, SkillFile, SkillPreview, SkippedFile } from "@/lib/types";

/**
 * 스킬 파일 내용. 신뢰하지 않는 글이라 마크다운으로 그리지 않고 글 그대로(pre) 보인다.
 */
export function SkillFiles({ files }: { files: SkillFile[] }) {
  return (
    <div className="skill-files" data-testid="skill-files">
      {files.map((file) => (
        <details key={file.path} className="skill-file" open={file.path === "SKILL.md"}>
          <summary>
            <code>{file.path}</code> <span className="muted small">{formatBytes(file.size)}</span>
          </summary>
          <pre className="pre-block skill-file-content">{file.content}</pre>
        </details>
      ))}
    </div>
  );
}

export function SkippedList({ skipped }: { skipped: SkippedFile[] }) {
  if (skipped.length === 0) return null;
  return (
    <div className="skipped small" data-testid="skipped">
      <p className="muted">받지 않는 파일 {skipped.length}개(저장하지 않습니다):</p>
      <ul>
        {skipped.map((s) => (
          <li key={s.path}>
            <code>{s.path}</code> <span className="muted">— {skipReasonText(s.reason)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** GitHub(마켓플레이스 포함) 미리 보기: 그 커밋으로 고정한 전체 내용. */
export function PreviewPane({ preview }: { preview: SkillPreview }) {
  const url = safeHttpsUrl(preview.url);
  return (
    <div className="preview" data-testid="skill-preview">
      <h3>{preview.name}</h3>
      {preview.description && <p className="small">{preview.description}</p>}
      <dl className="meta small">
        <dt>레포</dt>
        <dd>
          {url ? (
            <a href={url} target="_blank" rel="noopener noreferrer">
              {preview.repo}
            </a>
          ) : (
            preview.repo
          )}{" "}
          <code>{preview.path}</code>
        </dd>
        <dt>커밋</dt>
        <dd>
          <code title={preview.commitSha}>{shortSha(preview.commitSha)}</code>
        </dd>
        <dt>라이선스</dt>
        <dd>{preview.license ?? <span className="warn-text">없음 ⚠</span>}</dd>
        {preview.stars !== null && (
          <>
            <dt>별</dt>
            <dd>{preview.stars}</dd>
          </>
        )}
        <dt>크기</dt>
        <dd>
          {preview.files.length}개 파일 · {formatBytes(preview.totalSize)}
        </dd>
        <dt>내용 해시</dt>
        <dd>
          <code className="hash">{preview.contentHash}</code>
        </dd>
      </dl>
      {preview.existingSkillId && <p className="warn-text small">이미 설치한 스킬입니다. 설치하면 그 스킬을 이 내용으로 바꿉니다(신뢰는 다시 꺼집니다).</p>}
      <p className="muted small">이 내용은 설계 모델에게 주는 지시문이 됩니다. 설치는 지금 보이는 내용만 저장합니다.</p>
      <SkillFiles files={preview.files} />
      <SkippedList skipped={preview.skipped} />
    </div>
  );
}

/** 업데이트 확인의 바뀐 줄(unified diff 글 그대로). */
export function DiffList({ diff }: { diff: FileDiff[] }) {
  const labels: Record<FileDiff["status"], string> = { added: "추가", removed: "삭제", modified: "변경" };
  return (
    <div className="diff-list" data-testid="skill-diff">
      {diff.map((d) => (
        <details key={d.path} open>
          <summary>
            <code>{d.path}</code> <span className="badge tone-neutral">{labels[d.status] ?? d.status}</span>
          </summary>
          <pre className="pre-block diff">
            {d.diff.split("\n").map((line, i) => (
              <span key={i} className={line.startsWith("+") && !line.startsWith("+++") ? "diff-add" : line.startsWith("-") && !line.startsWith("---") ? "diff-del" : undefined}>
                {line}
                {"\n"}
              </span>
            ))}
          </pre>
        </details>
      ))}
    </div>
  );
}
