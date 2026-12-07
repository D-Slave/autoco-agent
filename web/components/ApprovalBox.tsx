"use client";

import { useState, type ReactNode } from "react";
import { useApi } from "@/components/SessionProvider";
import { ApiError, errorText } from "@/lib/api";
import type { Step } from "@/lib/types";

export const NOTE_MAX = 4000;

/** 사람 승인 단계(WAITING_HUMAN)의 승인·반려. 안내 글(waitMessage)은 텍스트로만. */
export function ApprovalBox({
  runId,
  step,
  rejectLoops = false,
  children,
  onDecided,
  onStale,
}: {
  runId: string;
  step: Step;
  /** 반려 출력이 앞 노드로 이어져 있으면 반려해도 실행이 끝나지 않는다(human.approval v2). */
  rejectLoops?: boolean;
  /** 무엇을 승인하는지(설계·변경·PR), 텍스트로 그린 것 */
  children?: ReactNode;
  onDecided: (step: Step) => void;
  /** 이미 다른 곳에서 결정됐을 때(409 STEP_NOT_WAITING) */
  onStale: () => void;
}) {
  const api = useApi();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const decide = async (action: "approve" | "reject") => {
    const question = rejectLoops
      ? "반려하면 메모를 지적으로 넘겨 앞 단계부터 다시 합니다. 반려할까요?"
      : "반려하면 이 실행은 '반려됨'으로 끝납니다. 반려할까요?";
    if (action === "reject" && !window.confirm(question)) return;
    setBusy(action);
    setError(null);
    try {
      const result = await api.post<Step>(
        `/api/runs/${encodeURIComponent(runId)}/steps/${encodeURIComponent(step.id)}/${action}`,
        { note },
      );
      onDecided(result);
    } catch (err) {
      setError(errorText(err));
      if (err instanceof ApiError && err.code === "STEP_NOT_WAITING") onStale();
    } finally {
      setBusy(null);
    }
  };

  const tooLong = note.length > NOTE_MAX;

  return (
    <section className="approval" data-testid="approval-box" aria-label="승인 대기">
      <h3>승인 대기</h3>
      {step.waitMessage && <p className="wait-message">{step.waitMessage}</p>}
      {children && <div className="approval-subjects">{children}</div>}
      {rejectLoops && <p className="muted small">반려하면 메모가 지적이 되어 앞 단계로 되돌아갑니다(되돌림 상한 안에서).</p>}
      <label htmlFor={`note-${step.id}`}>메모(선택)</label>
      <textarea
        id={`note-${step.id}`}
        rows={3}
        value={note}
        onChange={(e) => setNote(e.target.value)}
        aria-invalid={tooLong ? true : undefined}
      />
      <p className={tooLong ? "field-error small" : "muted small"}>
        {note.length} / {NOTE_MAX}
      </p>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <div className="row">
        <button type="button" className="btn btn-primary" disabled={busy !== null || tooLong} onClick={() => void decide("approve")}>
          {busy === "approve" ? "승인하는 중…" : "승인"}
        </button>
        <button type="button" className="btn btn-danger" disabled={busy !== null || tooLong} onClick={() => void decide("reject")}>
          {busy === "reject" ? "반려하는 중…" : "반려"}
        </button>
      </div>
    </section>
  );
}
