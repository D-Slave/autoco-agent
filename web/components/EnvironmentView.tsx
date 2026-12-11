"use client";

import { useState } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox } from "@/components/common";
import { useApi } from "@/components/SessionProvider";
import { UpdateSection } from "@/components/UpdateView";
import { CLAUDE_OUTDATED_HINT, formatBytes, formatTime, outdatedText } from "@/lib/format";
import { useLoad } from "@/lib/hooks";
import { noRunnerReady, toolReady } from "@/lib/runners";
import type { EnvironmentInfo, PollerInfo, SandboxInfo, ToolInfo } from "@/lib/types";

const SANDBOX_KINDS: Record<string, string> = {
  "sandbox-exec": "sandbox-exec(macOS)",
  bubblewrap: "bubblewrap(Linux)",
};

/** 샌드박스 시험 항목(P1 설계 4.1). 통과 = 실제로 막혔다. */
export const SANDBOX_CHECK_TITLES: Record<string, string> = {
  workWrite: "작업 폴더에는 쓸 수 있음",
  secretRead: "비밀 폴더 읽기가 막힘",
  outsideWrite: "작업 폴더 밖 쓰기가 막힘",
  network: "바깥 연결이 막힘",
};

/** 꼭 있어야 하는 도구인가: 필수 도구, 또는 실행기가 하나도 준비되지 않았을 때의 실행기(설계 P3 2장). */
export function toolNeeded(tool: ToolInfo, tools: ToolInfo[] = [tool]): boolean {
  return tool.runner === true ? noRunnerReady(tools) : tool.required;
}

/** 빨간 표시: 꼭 있어야 하는데 없거나 로그인이 안 됐거나 버전이 너무 낮음(계약 5장). */
export function toolProblem(tool: ToolInfo, tools: ToolInfo[] = [tool]): boolean {
  return toolNeeded(tool, tools) && !toolReady(tool);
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
      <p className="muted small">
        처음 쓰는 순서대로 보려면 <GuardedLink href="/setup/">시작하기</GuardedLink>를 여세요.
      </p>
      <ErrorBox error={env.error} onRetry={env.reload} />
      {!data && env.loading && <p className="muted">점검하는 중…</p>}
      {data && (
        <>
          <section>
            <h2>도구</h2>
            <ToolTable tools={data.tools} />
          </section>
          {data.sandbox && <SandboxSection sandbox={data.sandbox} />}
          {data.poller && <PollerSection poller={data.poller} />}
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
                  버전 {data.app.version}
                  {data.app.install && ` (${data.app.install === "release" ? "릴리스 묶음" : "git 체크아웃"})`} · 포트 {data.app.port} · 동시 단계 {data.app.concurrency} · 작업 폴더 보관 {data.app.retentionDays}일
                </dd>
              </div>
            </dl>
          </section>
          <UpdateSection />
        </>
      )}
    </main>
  );
}

export function ToolTable({ tools }: { tools: ToolInfo[] }) {
  return (
    <>
      {noRunnerReady(tools) && (
        <p className="field-error" data-testid="no-runner">
          실행기({tools
            .filter((t) => t.runner === true)
            .map((t) => t.name)
            .join("·")}
          )가 하나도 준비되지 않았습니다. 하나 이상 설치하고 로그인하세요.
        </p>
      )}
      <ToolRows tools={tools} />
    </>
  );
}

function ToolRows({ tools }: { tools: ToolInfo[] }) {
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
        {tools.map((tool) => {
          const needed = toolNeeded(tool, tools);
          return (
          <tr key={tool.name} className={toolProblem(tool, tools) ? "row-bad" : undefined} data-tool={tool.name}>
            <td>
              <code>{tool.name}</code>
            </td>
            <td>{tool.runner === true ? "실행기(하나 이상)" : tool.required ? "필수" : "선택"}</td>
            <td>
              {tool.installed ? <span className="badge tone-ok">있음</span> : <span className={`badge ${needed ? "tone-bad" : "tone-muted"}`}>없음</span>}
            </td>
            <td className="small">{tool.version ?? "-"}</td>
            <td data-testid="tool-outdated">
              {tool.outdated === true ? (
                <span className={`badge ${needed ? "tone-bad" : "tone-warn"}`}>{outdatedText(true)}</span>
              ) : tool.outdated === false ? (
                <span className="badge tone-ok">{outdatedText(false)}</span>
              ) : (
                "-"
              )}
            </td>
            <td>
              {tool.loggedIn === false ? (
                <span className={`badge ${needed ? "tone-bad" : "tone-warn"}`}>{loginText(tool.loggedIn)}</span>
              ) : tool.loggedIn === true ? (
                <span className="badge tone-ok">{loginText(tool.loggedIn)}</span>
              ) : (
                "-"
              )}
            </td>
            <td className="small">{toolHint(tool)}</td>
          </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function SandboxSection({ sandbox }: { sandbox: SandboxInfo }) {
  return (
    <section data-testid="sandbox" data-available={sandbox.available ? "true" : "false"}>
      <h2>샌드박스</h2>
      <p>
        {sandbox.available ? <span className="badge tone-ok">쓸 수 있음</span> : <span className="badge tone-bad">쓸 수 없음</span>}{" "}
        {sandbox.kind ? (SANDBOX_KINDS[sandbox.kind] ?? sandbox.kind) : "이 OS에서 쓸 샌드박스가 없습니다"}
        {sandbox.version && <span className="muted small"> {sandbox.version}</span>}
        {sandbox.checkedAt && <span className="muted small"> · 시험 {formatTime(sandbox.checkedAt)}</span>}
      </p>
      {sandbox.checks.length > 0 && (
        <ul className="check-list">
          {sandbox.checks.map((c) => (
            <li key={c.name} data-check={c.name}>
              {c.passed ? <span className="badge tone-ok">통과</span> : <span className="badge tone-bad">실패</span>} {SANDBOX_CHECK_TITLES[c.name] ?? c.name}
            </li>
          ))}
        </ul>
      )}
      {!sandbox.available && (
        <p className="small">명령을 실행하는 노드(구현·검사)와 리뷰·설계 노드는 샌드박스 없이 시작하지 않습니다.</p>
      )}
      {sandbox.hint && <p className="small hint-text">{sandbox.hint}</p>}
    </section>
  );
}

export function PollerSection({ poller }: { poller: PollerInfo }) {
  const limited = poller.rateLimitedUntil;
  return (
    <section data-testid="poller">
      <h2>라벨 확인</h2>
      <dl className="kv">
        <div>
          <dt>켜진 흐름</dt>
          <dd>{poller.activeFlows}개</dd>
        </div>
        <div>
          <dt>마지막 확인</dt>
          <dd>{poller.lastPollAt ? formatTime(poller.lastPollAt) : "아직 없음"}</dd>
        </div>
        {limited && (
          <div>
            <dt>호출 한도</dt>
            <dd>
              <span className="badge tone-warn">대기</span> GitHub 호출 한도에 걸려 {formatTime(limited)}까지 확인을 미룹니다
            </dd>
          </div>
        )}
      </dl>
    </section>
  );
}
