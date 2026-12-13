"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { ApiError, errorText } from "@/lib/api";
import {
  breachText,
  formatAmount,
  fromForm,
  hasAnyLimit,
  LIMIT_SCOPES,
  MEASURE_NAMES,
  meterLevel,
  SCOPE_NAMES,
  toForm,
  type Breach,
  type FormErrors,
  type LimitMeasure,
  type LimitScope,
  type LimitsForm,
  type LimitsReport,
  type MeterLevel,
} from "@/lib/budget";
import { browserZone } from "@/lib/format";
import { useLoad } from "@/lib/hooks";

export const LIMITS_PATH = "/api/usage/limits";
export const LIMITS_HREF = "/usage/#limits";

export function useLimits() {
  const api = useApi();
  return useLoad("usage-limits", () => api.get<LimitsReport>(LIMITS_PATH));
}

const LEVEL_TEXT: Record<MeterLevel, string> = { ok: "", warn: "알림 기준 넘음", over: "한도에 닿음" };
const LEVEL_ICON: Record<MeterLevel, string> = { ok: "", warn: "⚠", over: "⛔" };

/** 쓴 양/한도 막대. 색만으로 알리지 않도록 아이콘과 글을 함께 둔다. */
export function LimitMeter({
  scope,
  measure,
  used,
  limit,
  warnAt,
}: {
  scope: LimitScope;
  measure: LimitMeasure;
  used: number;
  limit: number;
  warnAt: number;
}) {
  const level = meterLevel(used, limit, warnAt);
  const percent = limit > 0 ? (used / limit) * 100 : 0;
  const label = `${SCOPE_NAMES[scope]} ${MEASURE_NAMES[measure]}`;
  const text = `${formatAmount(measure, used)} / ${formatAmount(measure, limit)} (${Math.floor(percent)}%)`;
  return (
    <div className={`limit-meter limit-${level}`} data-testid={`meter-${scope}-${measure}`} data-level={level}>
      <div className="limit-meter-head">
        <span>{label}</span>
        <span className="num">
          {level !== "ok" && (
            <span className="limit-flag">
              <span aria-hidden="true">{LEVEL_ICON[level]}</span> {LEVEL_TEXT[level]} ·{" "}
            </span>
          )}
          {text}
        </span>
      </div>
      <div
        className="limit-bar"
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={limit}
        aria-valuenow={Math.min(used, limit)}
        aria-valuetext={level === "ok" ? text : `${text}, ${LEVEL_TEXT[level]}`}
      >
        <span style={{ width: `${Math.min(100, percent)}%` }} />
        <i className="limit-warn-mark" style={{ left: `${warnAt * 100}%` }} aria-hidden="true" />
      </div>
    </div>
  );
}

/** 사용량 화면 위 한도 칸(설계 P5 4.5). */
export function LimitsSection() {
  const loaded = useLimits();
  const [editing, setEditing] = useState(false);
  const ref = useRef<HTMLElement>(null);
  const data = loaded.data;

  // 한도 바꾸기 링크(`/usage/#limits`)로 왔으면 불러온 뒤 이 칸으로 옮긴다.
  useEffect(() => {
    if (data && typeof window !== "undefined" && window.location.hash === "#limits") {
      ref.current?.scrollIntoView?.({ block: "start" });
    }
  }, [data]);

  return (
    <section className="card" id="limits" ref={ref} data-testid="usage-limits">
      <div className="row">
        <h2 className="grow">한도</h2>
        <button type="button" className="btn" disabled={!data} onClick={() => setEditing(true)} data-testid="limits-edit">
          한도 바꾸기
        </button>
      </div>
      <ErrorBox error={loaded.error} onRetry={loaded.reload} />
      {loaded.loading && !data && <p className="muted">불러오는 중…</p>}
      {data && <LimitsSummary report={data} />}
      {editing && data && (
        <LimitsDialog
          report={data}
          onClose={() => setEditing(false)}
          onSaved={(next) => {
            loaded.setData(() => next);
            setEditing(false);
          }}
          onStale={loaded.reload}
        />
      )}
    </section>
  );
}

function LimitsSummary({ report }: { report: LimitsReport }) {
  const { limits, used } = report;
  if (!hasAnyLimit(limits)) {
    return (
      <p className="muted small" data-testid="limits-none">
        한도가 없습니다. 실행 한 번·하루·한 달에 쓸 비용이나 토큰의 상한을 정하면, 닿을 때 모델 단계를 더 시작하지 않습니다.
      </p>
    );
  }
  const windows = (["day", "month"] as const).filter((scope) => limits[scope].costUsd !== null || limits[scope].tokens !== null);
  const unknown = Math.max(...windows.map((scope) => (limits[scope].costUsd !== null ? used[scope].unknownCostSteps : 0)), 0);
  return (
    <>
      {report.exceeded && (
        <div className="alert alert-bad" role="alert" data-testid="limits-exceeded">
          <span>
            <span aria-hidden="true">⛔</span> 한도에 닿아 새 실행과 모델 단계를 시작하지 않습니다: {breachText(report.exceeded)}
          </span>
        </div>
      )}
      <div className="limit-meters">
        {windows.map((scope) =>
          (["costUsd", "tokens"] as const).map((measure) => {
            const limit = limits[scope][measure];
            if (limit === null) return null;
            return <LimitMeter key={`${scope}-${measure}`} scope={scope} measure={measure} used={used[scope][measure]} limit={limit} warnAt={limits.warnAt} />;
          }),
        )}
      </div>
      <p className="muted small" data-testid="limits-notes">
        {limits.run.costUsd !== null || limits.run.tokens !== null ? (
          <>
            실행 한 번:{" "}
            {(["costUsd", "tokens"] as const)
              .filter((m) => limits.run[m] !== null)
              .map((m) => `${MEASURE_NAMES[m]} ${formatAmount(m, limits.run[m] as number)}`)
              .join(" · ")}
            .{" "}
          </>
        ) : null}
        하루·한 달은 {report.timezone} 시간 기준, 알림 기준 {Math.round(limits.warnAt * 100)}%.
        {unknown > 0 ? ` 비용을 모르는 단계 ${unknown}개(Codex·도중까지 센 단계)는 비용 한도에 들어가지 않습니다.` : ""}
      </p>
    </>
  );
}

const FIELD_LABEL: Record<LimitMeasure, string> = { costUsd: "비용($)", tokens: "토큰" };

/** 한도 바꾸기 창: 실행 한 번·하루·한 달의 비용·토큰과 알림 기준(%). 비우면 한도 없음. */
export function LimitsDialog({
  report,
  onClose,
  onSaved,
  onStale,
}: {
  report: LimitsReport;
  onClose: () => void;
  onSaved: (next: LimitsReport) => void;
  onStale: () => void;
}) {
  const api = useApi();
  const [form, setForm] = useState<LimitsForm>(() => toForm(report.limits));
  const [errors, setErrors] = useState<FormErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const setField = (scope: LimitScope, measure: LimitMeasure, value: string) =>
    setForm((current) => ({ ...current, [scope]: { ...current[scope], [measure]: value } }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const { body, errors: found } = fromForm(form, report.version, browserZone());
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.put<LimitsReport>(LIMITS_PATH, body));
    } catch (err) {
      if (err instanceof ApiError && err.code === "VERSION_CONFLICT") {
        setError("다른 창에서 한도가 바뀌었습니다. 창을 닫고 새 값을 확인한 뒤 다시 바꾸세요.");
        onStale();
      } else {
        if (err instanceof ApiError && err.code === "INVALID_REQUEST") {
          const fromServer: FormErrors = {};
          for (const field of err.fields) fromServer[field] = "서버가 받지 않은 값입니다";
          setErrors(fromServer);
        }
        setError(errorText(err));
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="dialog-backdrop" role="presentation" onClick={onClose}>
      <div
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="limits-title"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
        }}
      >
        <h2 id="limits-title">한도 바꾸기</h2>
        <p className="muted small">
          비운 칸은 한도가 없습니다. 한도에 닿으면 모델 단계를 더 시작하지 않고 그 단계를 실패로 끝냅니다. 동시에 도는 단계나 끝나야 아는 Claude 비용 때문에 조금 넘을 수 있습니다.
        </p>
        <p className="muted small" data-testid="limits-subscription">
          비용은 API 가격으로 셈한 추정값이라 구독(Pro·Max) 청구와 다릅니다. 구독으로 쓴다면 토큰 한도를 쓰세요. 토큰은 입력+출력+캐시 쓰기로 셉니다(캐시 읽기 뺌).
        </p>
        <form onSubmit={submit} noValidate data-testid="limits-form">
          <table className="table limits-table">
            <thead>
              <tr>
                <th>범위</th>
                <th>{FIELD_LABEL.costUsd}</th>
                <th>{FIELD_LABEL.tokens}</th>
              </tr>
            </thead>
            <tbody>
              {LIMIT_SCOPES.map((scope) => (
                <tr key={scope}>
                  <th scope="row">{SCOPE_NAMES[scope]}</th>
                  {(["costUsd", "tokens"] as const).map((measure) => {
                    const key = `${scope}.${measure}`;
                    const id = `limit-${scope}-${measure}`;
                    return (
                      <td key={measure}>
                        <input
                          id={id}
                          name={key}
                          inputMode={measure === "costUsd" ? "decimal" : "numeric"}
                          aria-label={`${SCOPE_NAMES[scope]} ${FIELD_LABEL[measure]}`}
                          aria-invalid={errors[key] ? true : undefined}
                          aria-describedby={errors[key] ? `${id}-error` : undefined}
                          placeholder="없음"
                          value={form[scope][measure]}
                          disabled={busy}
                          onChange={(e) => setField(scope, measure, e.target.value)}
                        />
                        {errors[key] && (
                          <p id={`${id}-error`} className="field-error small">
                            {errors[key]}
                          </p>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="field">
            <label htmlFor="limit-warn">알림 기준(%)</label>
            <input
              id="limit-warn"
              inputMode="numeric"
              aria-invalid={errors.warnAt ? true : undefined}
              aria-describedby="limit-warn-help"
              value={form.warnPercent}
              disabled={busy}
              onChange={(e) => setForm((current) => ({ ...current, warnPercent: e.target.value }))}
            />
            <p id="limit-warn-help" className="muted small">
              하루·한 달 한도의 이만큼을 처음 넘으면 그날·그달 한 번 알립니다(50~100).
            </p>
            {errors.warnAt && <p className="field-error small">{errors.warnAt}</p>}
          </div>
          {error && (
            <div className="alert alert-bad" role="alert">
              {error}
            </div>
          )}
          <div className="row end">
            <button type="button" className="btn" onClick={onClose} disabled={busy}>
              닫기
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "저장하는 중…" : "저장"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

/**
 * 실행 창·설계 시작 단추 위의 안내(설계 P5 4.5): 하루·한 달 한도에 이미 닿았거나
 * 시작 요청이 409 BUDGET_EXCEEDED로 막혔으면 이유와 한도 바꾸기 링크.
 */
export function BudgetBlock({ breach }: { breach?: Breach | null }) {
  const loaded = useLimits();
  const shown = breach ?? loaded.data?.exceeded ?? null;
  if (!shown) return null;
  return (
    <div className="alert alert-bad" role="alert" data-testid="budget-block">
      <span>
        <span aria-hidden="true">⛔</span> 비용 한도에 닿아 실행을 시작할 수 없습니다: {breachText(shown)}.{" "}
        <GuardedLink href={LIMITS_HREF}>한도 바꾸기</GuardedLink>
      </span>
    </div>
  );
}
