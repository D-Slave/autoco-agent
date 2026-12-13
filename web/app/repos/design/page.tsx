"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Notice } from "@/components/common";
import { IssueDesignView } from "@/components/IssueDetailView";

function Design() {
  const params = useSearchParams();
  const id = params.get("id");
  const number = Number(params.get("n"));
  if (!id || !Number.isInteger(number) || number <= 0) return <Notice tone="warn">레포 id나 이슈 번호가 없습니다.</Notice>;
  return <IssueDesignView key={`${id}:${number}`} repoId={id} number={number} />;
}

export default function IssueDesignPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Design />
    </Suspense>
  );
}
