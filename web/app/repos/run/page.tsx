"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Notice } from "@/components/common";
import { IssueFlowRunView } from "@/components/IssueDetailView";

function Run() {
  const params = useSearchParams();
  const id = params.get("id");
  const flow = params.get("flow");
  const number = Number(params.get("n"));
  if (!id || !flow || !Number.isInteger(number) || number <= 0) return <Notice tone="warn">레포 id·이슈 번호·흐름이 없습니다.</Notice>;
  return <IssueFlowRunView key={`${id}:${number}:${flow}`} repoId={id} number={number} flowId={flow} />;
}

export default function IssueRunPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Run />
    </Suspense>
  );
}
