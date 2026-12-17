"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Notice } from "@/components/common";
import { IssueDetailView } from "@/components/IssueDetailView";

function Detail() {
  const params = useSearchParams();
  const id = params.get("id");
  const number = Number(params.get("n"));
  if (!id || !Number.isInteger(number) || number <= 0) return <Notice tone="warn">레포 id나 이슈 번호가 없습니다.</Notice>;
  return <IssueDetailView key={`${id}:${number}`} repoId={id} number={number} runId={params.get("run")} editFlowId={params.get("edit")} />;
}

export default function IssuePage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Detail />
    </Suspense>
  );
}
