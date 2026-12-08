"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { RunList } from "@/components/RunList";

function Runs() {
  const params = useSearchParams();
  return <RunList flowId={params.get("flowId")} status={params.get("status")} period={params.get("period")} />;
}

export default function RunsPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Runs />
    </Suspense>
  );
}
