"use client";

import { useState } from "react";
import { ErrorBox, Notice } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { ApiError, errorText } from "@/lib/api";
import { formatTime } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import type { NotificationEvent, NotificationSettings, SlackProblem } from "@/lib/types";

export const EVENT_LABELS: Record<NotificationEvent, string> = {
  waitingHuman: "사람 승인 대기",
  failed: "실행 실패",
  succeeded: "실행 성공",
  rejectedOrCancelled: "반려·취소로 끝남",
  labelTriggered: "라벨 트리거가 실행을 시작함",
  budgetExceeded: "비용 한도에 닿음(모델 단계를 멈춤·라벨 실행을 건너뜀)",
  budgetWarning: "비용 한도 알림 기준을 넘음(하루·한 달에 한 번)",
};

export const SLACK_PROBLEMS: Record<SlackProblem, string> = {
  missing: "주소가 없습니다",
  bad_url: "주소가 https://hooks.slack.com/services/ 로 시작하지 않습니다",
  bad_permissions: "파일 권한이 너무 넓습니다. chmod 600 으로 나만 읽게 하세요",
  not_owner: "파일 주인이 서버를 띄운 사용자가 아닙니다",
  symlink: "파일이 링크입니다. 링크가 아닌 파일에 두세요",
  too_large: "파일이 64KB를 넘습니다",
};

/** 시험 보내기 실패를 사람이 읽을 글로. */
export function testErrorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "SLACK_NOT_CONFIGURED") {
      const reason = error.extra.reason as SlackProblem | undefined;
      return `${error.message}: ${reason && SLACK_PROBLEMS[reason] ? SLACK_PROBLEMS[reason] : "이유를 알 수 없습니다"}`;
    }
    if (error.code === "NOTIFY_FAILED" && typeof error.extra.detail === "string") return `${error.message}: ${error.extra.detail}`;
  }
  return errorText(error);
}

export function NotificationsView() {
  const api = useApi();
  const loaded = useLoad("notification-settings", () => api.get<NotificationSettings>("/api/notifications/settings"));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [testing, setTesting] = useState<"desktop" | "slack" | null>(null);
  const [result, setResult] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);

  const save = async (body: Record<string, unknown>) => {
    setSaving(true);
    setError(null);
    try {
      const next = await api.put<NotificationSettings>("/api/notifications/settings", body);
      loaded.setData(() => next);
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  const test = async (channel: "desktop" | "slack") => {
    setTesting(channel);
    setResult(null);
    try {
      await api.post(`/api/notifications/test`, { channel });
      setResult({ tone: "ok", text: channel === "desktop" ? "데스크톱 알림을 보냈습니다." : "Slack으로 보냈습니다." });
    } catch (err) {
      setResult({ tone: "bad", text: testErrorText(err) });
    } finally {
      setTesting(null);
      loaded.reload();
    }
  };

  const data = loaded.data;
  return (
    <main>
      <div className="page-head">
        <h1>알림</h1>
      </div>
      <p className="muted">
        승인이 필요하거나 실행이 끝나면 알립니다. 알림에는 흐름 이름·레포·이슈 번호·PR 번호·이 컴퓨터의 실행 주소만 넣고, 이슈 제목·본문이나 모델이 쓴 글은 넣지 않습니다.
      </p>
      <ErrorBox error={loaded.error} onRetry={loaded.reload} />
      <ErrorBox error={error} />
      {result && <Notice tone={result.tone}>{result.text}</Notice>}
      {loaded.loading && !data && <p className="muted">불러오는 중…</p>}

      {data && (
        <>
          <section className="card" data-testid="notify-events">
            <h2>언제 알릴까요</h2>
            {(Object.keys(EVENT_LABELS) as NotificationEvent[]).map((key) => (
              <label key={key} className="check-row">
                <input
                  type="checkbox"
                  checked={data.events[key]}
                  disabled={saving}
                  data-event={key}
                  onChange={(e) => void save({ events: { [key]: e.target.checked } })}
                />
                {EVENT_LABELS[key]}
              </label>
            ))}
            <p className="muted small">
              같은 사건이 1분 안에 몰리면 하나로 묶어 보냅니다. 한도에 닿아 실패한 실행은 &lsquo;실행 실패&rsquo; 대신 &lsquo;비용 한도에 닿음&rsquo;으로 한 번만 알립니다.
            </p>
          </section>

          <section className="card" data-testid="notify-desktop">
            <h2>데스크톱 알림</h2>
            <label className="check-row">
              <input
                type="checkbox"
                checked={data.channels.desktop.enabled}
                disabled={saving}
                onChange={(e) => void save({ channels: { desktop: { enabled: e.target.checked } } })}
              />
              보내기 {data.channels.desktop.tool && <code>{data.channels.desktop.tool}</code>}
            </label>
            {!data.channels.desktop.available && data.channels.desktop.hint && <Notice tone="warn">{data.channels.desktop.hint}</Notice>}
            {data.channels.desktop.tool === "osascript" && (
              <p className="muted small">처음 보낼 때 macOS가 &lsquo;스크립트 편집기&rsquo; 알림을 허용할지 물을 수 있습니다. 알림을 눌러도 화면이 열리지는 않습니다.</p>
            )}
            <button type="button" className="btn" disabled={testing !== null || !data.channels.desktop.available} onClick={() => void test("desktop")}>
              {testing === "desktop" ? "보내는 중…" : "시험 보내기"}
            </button>
          </section>

          <section className="card" data-testid="notify-slack">
            <h2>Slack</h2>
            <label className="check-row">
              <input
                type="checkbox"
                checked={data.channels.slack.enabled}
                disabled={saving}
                onChange={(e) => void save({ channels: { slack: { enabled: e.target.checked } } })}
              />
              보내기(주소가 있을 때)
            </label>
            {data.channels.slack.configured ? (
              <p data-testid="slack-status">
                설정됨({data.channels.slack.source === "env" ? "환경변수" : "환경변수 파일"}) · 주소 끝 <code>…{data.channels.slack.suffix}</code>
              </p>
            ) : (
              <p data-testid="slack-status">설정되지 않았습니다.</p>
            )}
            {data.channels.slack.problem && <Notice tone="warn">{SLACK_PROBLEMS[data.channels.slack.problem] ?? data.channels.slack.problem}</Notice>}
            <details>
              <summary>주소 넣는 법</summary>
              <p className="small">
                Slack에서 들어오는 웹훅(Incoming Webhook)을 만든 뒤, 주소를 아래 파일에 한 줄로 넣고 나만 읽게 하세요. 주소는 비밀값이라 화면·DB에는 넣지 않습니다. 고친 뒤 서버를 다시 켤 필요는 없습니다.
              </p>
              <pre className="small">
                {`# ${data.channels.slack.envFile}\nAUTOCO_AGENT_SLACK_WEBHOOK_URL=https://hooks.slack.com/services/…\n\nchmod 600 ${data.channels.slack.envFile}`}
              </pre>
              <p className="muted small">서버를 띄운 셸의 환경변수 AUTOCO_AGENT_SLACK_WEBHOOK_URL이 있으면 그것이 이깁니다.</p>
            </details>
            <button type="button" className="btn" disabled={testing !== null} onClick={() => void test("slack")}>
              {testing === "slack" ? "보내는 중…" : "시험 보내기"}
            </button>
          </section>

          {data.lastFailure && (
            <section className="card" data-testid="notify-last-failure">
              <h2>마지막 실패</h2>
              <p className="small">
                {data.lastFailure.channel === "desktop" ? "데스크톱" : "Slack"} · {formatTime(data.lastFailure.at)} · {data.lastFailure.detail}
              </p>
            </section>
          )}
        </>
      )}
    </main>
  );
}
