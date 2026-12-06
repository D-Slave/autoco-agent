"use client";

import type { ReactNode } from "react";
import { useApi } from "@/components/SessionProvider";
import { errorText } from "@/lib/api";
import { statusLabel, toneOf } from "@/lib/format";
import { indexNodeTypes, type NodeTypeIndex } from "@/lib/graph";
import { useLoad } from "@/lib/hooks";
import type { NodeTypesResponse } from "@/lib/types";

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
