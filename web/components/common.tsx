"use client";

import type { ReactNode } from "react";
import { useApi } from "@/components/SessionProvider";
import { errorText } from "@/lib/api";
import { statusLabel, toneOf } from "@/lib/format";
import { indexNodeTypes, type NodeTypeIndex } from "@/lib/graph";
import { useLoad } from "@/lib/hooks";
import type { EnvironmentInfo, NodeTypesResponse, ToolInfo } from "@/lib/types";

export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`badge tone-${toneOf(status)}`} data-status={status}>
      {statusLabel(status)}
    </span>
  );
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (!error) return null;
  return (
    <div className="alert alert-bad" role="alert">
      <span>{errorText(error)}</span>
      {onRetry && (
        <button type="button" className="btn btn-small" onClick={onRetry}>
          다시 시도
        </button>
      )}
    </div>
  );
}

export function Notice({ tone, children }: { tone: "bad" | "warn" | "ok" | "info"; children: ReactNode }) {
  return (
    <div className={`alert alert-${tone}`} role={tone === "bad" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export interface NodeTypesData {
  response: NodeTypesResponse;
  index: NodeTypeIndex;
}

// 노드 종류는 서버가 코드로만 정해 실행 중에 바뀌지 않는다: 한 번 받은 것을 다시 쓴다
let cachedNodeTypes: NodeTypesData | null = null;

export function useNodeTypes() {
  const api = useApi();
  return useLoad<NodeTypesData>("node-types", async () => {
    if (cachedNodeTypes) return cachedNodeTypes;
    const response = await api.get<NodeTypesResponse>("/api/node-types");
    cachedNodeTypes = { response, index: indexNodeTypes(response.nodeTypes) };
    return cachedNodeTypes;
  });
}

/** 환경 점검의 도구 목록(실행기 노드의 설치·로그인 표시용). `needed`일 때만 묻는다. 모르면 undefined. */
export function useEnvironmentTools(needed: boolean): ToolInfo[] | undefined {
  const api = useApi();
  const env = useLoad<EnvironmentInfo>(needed ? "environment" : null, () => api.get<EnvironmentInfo>("/api/environment"));
  return needed ? env.data?.tools : undefined;
}

/** 샌드박스를 못 쓰는지(환경 점검). `needed`일 때만 묻는다. 모르면(불러오는 중·오류·옛 서버) false. */
export function useSandboxUnavailable(needed: boolean): boolean {
  const api = useApi();
  const env = useLoad<EnvironmentInfo>(needed ? "environment" : null, () => api.get<EnvironmentInfo>("/api/environment"));
  return needed && env.data?.sandbox?.available === false;
}
