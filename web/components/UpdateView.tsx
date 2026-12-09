"use client";

import { useState } from "react";
import { ErrorBox } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { formatTime } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import type { UpdateReport } from "@/lib/types";
import { safeReleaseUrl, UPDATE_DISABLED_TEXT, updateBannerVisible } from "@/lib/update";

/** 화면 위 "새 버전" 띠(P2 설계 6.3). 자동으로 받거나 바꾸지 않는다. 그 버전에 대해 닫을 수 있다. */
export function UpdateBanner() {
  const api = useApi();
  const loaded = useLoad("update", () => api.get<UpdateReport>("/api/update"));
  const [busy, setBusy] = useState(false);
  const report = loaded.data;
  if (!report || !updateBannerVisible(report)) return null;
  const url = safeReleaseUrl(report.url);

  const dismiss = async () => {
    if (!report.latest) return;
    setBusy(true);
    try {
      const next = await api.post<UpdateReport>("/api/update/dismiss", { version: report.latest });
      loaded.setData(() => next);
    } catch {
      setBusy(false);
    }
  };

  return (
    <div className="update-banner" data-testid="update-banner" role="status">
      <span>
        새 버전 <strong>{report.latest}</strong>이 있습니다(지금 {report.current}).{" "}
        {url && (
          <a href={url} target="_blank" rel="noopener noreferrer">
            릴리스 노트
          </a>
        )}
      </span>
      <button type="button" className="btn btn-small" disabled={busy} onClick={() => void dismiss()}>
        닫기
      </button>
    </div>
  );
}

/** 환경 점검 화면의 업데이트 확인 칸: 상태와 켜기·끄기. */
export function UpdateSection() {
  const api = useApi();
  const loaded = useLoad("update-section", () => api.get<UpdateReport>("/api/update"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const report = loaded.data;

  const toggle = async (enabled: boolean) => {
    setBusy(true);
    setError(null);
    try {
      const next = await api.put<UpdateReport>("/api/update/settings", { enabled });
      loaded.setData(() => next);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  const url = safeReleaseUrl(report?.url);
  return (
    <section data-testid="update-section">
      <h2>업데이트 확인</h2>
      <ErrorBox error={loaded.error} onRetry={loaded.reload} />
      <ErrorBox error={error} />
      {report && (
        <>
          <label className="row">
            <input
              type="checkbox"
              checked={report.enabled}
              disabled={busy || report.disabledReason === "env" || report.disabledReason === "host"}
              onChange={(e) => void toggle(e.target.checked)}
            />
            하루 한 번 새 버전이 있는지 확인(gh로 최신 릴리스 번호만 읽습니다. 자동으로 받지 않습니다)
          </label>
          {report.disabledReason && <p className="muted small">{UPDATE_DISABLED_TEXT[report.disabledReason]}</p>}
          <dl className="kv">
            <div>
              <dt>지금 버전</dt>
              <dd>{report.current}</dd>
            </div>
            {report.enabled && (
              <div>
                <dt>최신 릴리스</dt>
                <dd>
                  {report.latest ?? "아직 모름"}
                  {report.newer === true && <span className="badge tone-bad"> 새 버전</span>}
                  {report.newer === false && <span className="badge tone-ok"> 최신</span>}
                  {url && (
                    <>
                      {" "}
                      <a href={url} target="_blank" rel="noopener noreferrer">
                        릴리스 노트
                      </a>
                    </>
                  )}
                  {report.checkedAt && <span className="muted small"> · 확인 {formatTime(report.checkedAt)}</span>}
                </dd>
              </div>
            )}
          </dl>
        </>
      )}
    </section>
  );
}
