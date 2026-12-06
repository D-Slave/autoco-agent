"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { FlowEditor } from "@/components/FlowEditor";
import { Notice } from "@/components/common";

// 정적 내보내기라 경로 변수 대신 `?id=`를 쓴다
function EditPage() {
  const id = useSearchParams().get("id");
  if (!id) return <Notice tone="warn">흐름 id가 없습니다.</Notice>;
  return <FlowEditor key={id} flowId={id} />;
}

export default function FlowEditPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <EditPage />
    </Suspense>
  );
}
