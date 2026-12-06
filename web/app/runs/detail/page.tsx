"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Notice } from "@/components/common";
import { RunDetailView } from "@/components/RunDetailView";

function Detail() {
  const id = useSearchParams().get("id");
  if (!id) return <Notice tone="warn">실행 id가 없습니다.</Notice>;
  return <RunDetailView key={id} runId={id} />;
}

export default function RunDetailPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Detail />
    </Suspense>
  );
}
