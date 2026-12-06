"use client";

import { useState } from "react";
import { ErrorBox } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { CLAUDE_OUTDATED_HINT, formatBytes, outdatedText } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import type { EnvironmentInfo, ToolInfo } from "@/lib/types";

/** 빨간 표시: 필수인데 없거나 로그인이 안 됐거나 버전이 너무 낮음(계약 5장). */
export function toolProblem(tool: ToolInfo): boolean {
  return tool.required && (!tool.installed || tool.loggedIn === false || tool.outdated === true);
}

/** 안내 글: 서버가 준 고정 문구. 버전이 낮은데 문구가 없으면 화면의 안내. */
export function toolHint(tool: ToolInfo): string {
  if (tool.hint) return tool.hint;
  if (tool.outdated === true) return CLAUDE_OUTDATED_HINT;
  return "";
}

function loginText(value: boolean | null): string {
  if (value === true) return "로그인됨";
  if (value === false) return "로그인 안 됨";
  return "-";
}

export function EnvironmentView() {
  const api = useApi();
  const [refreshNonce, setRefreshNonce] = useState(0);
  const env = useLoad(`environment:${refreshNonce}`, () =>
    api.get<EnvironmentInfo>(refreshNonce > 0 ? "/api/environment?refresh=1" : "/api/environment"),
  );
  const data = env.data;

  return (
    <main>
      <div className="page-head">
        <h1>환경 점검</h1>
        <button type="button" className="btn" disabled={env.loading} onClick={() => setRefreshNonce((n) => n + 1)}>
          {env.loading ? "점검하는 중…" : "다시 점검"}
        </button>
      </div>
      <ErrorBox error={env.error} onRetry={env.reload} />
      {!data && env.loading && <p className="muted">점검하는 중…</p>}
      {data && (
        <>
          <section>
            <h2>도구</h2>
            <ToolTable tools={data.tools} />
          </section>
          <section>
            <h2>이 컴퓨터</h2>
            <dl className="kv">
              <div>
                <dt>OS</dt>
                <dd>
                  {data.os.name} {data.os.version}{" "}
                  {data.os.supported ? <span className="badge tone-ok">지원</span> : <span className="badge tone-bad">지원하지 않음</span>}
                </dd>
              </div>
              <div>
                <dt>파이썬</dt>
                <dd>{data.python.version}</dd>
              </div>
              <div>
                <dt>데이터 폴더</dt>
                <dd>
                  <code>{data.dataDir.path}</code> ({formatBytes(data.dataDir.sizeBytes)})
                </dd>
              </div>
              <div>
                <dt>앱</dt>
                <dd>
                  버전 {data.app.version} · 포트 {data.app.port} · 동시 단계 {data.app.concurrency} · 작업 폴더 보관 {data.app.retentionDays}일
                </dd>
              </div>
            </dl>
          </section>
        </>
      )}
    </main>
  );
}

export function ToolTable({ tools }: { tools: ToolInfo[] }) {
  return (
    <table className="table" data-testid="tool-table">
      <thead>
        <tr>
          <th>도구</th>
          <th>필수</th>
          <th>설치</th>
          <th>버전</th>
          <th>버전 상태</th>
          <th>로그인</th>
          <th>안내</th>
        </tr>
      </thead>
      <tbody>
        {tools.map((tool) => (
          <tr key={tool.name} className={toolProblem(tool) ? "row-bad" : undefined} data-tool={tool.name}>
            <td>
              <code>{tool.name}</code>
            </td>
            <td>{tool.required ? "필수" : "선택"}</td>
            <td>
              {tool.installed ? <span className="badge tone-ok">있음</span> : <span className={`badge ${tool.required ? "tone-bad" : "tone-muted"}`}>없음</span>}
            </td>
            <td className="small">{tool.version ?? "-"}</td>
            <td data-testid="tool-outdated">
              {tool.outdated === true ? (
                <span className={`badge ${tool.required ? "tone-bad" : "tone-warn"}`}>{outdatedText(true)}</span>
              ) : tool.outdated === false ? (
                <span className="badge tone-ok">{outdatedText(false)}</span>
              ) : (
                "-"
              )}
            </td>
            <td>
              {tool.loggedIn === false ? (
                <span className={`badge ${tool.required ? "tone-bad" : "tone-warn"}`}>{loginText(tool.loggedIn)}</span>
              ) : tool.loggedIn === true ? (
                <span className="badge tone-ok">{loginText(tool.loggedIn)}</span>
              ) : (
                "-"
              )}
            </td>
            <td className="small">{toolHint(tool)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
