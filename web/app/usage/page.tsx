"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { UsageView, usageDays } from "@/components/UsageView";

function Usage() {
  const params = useSearchParams();
  return <UsageView days={usageDays(params.get("days"))} flowId={params.get("flowId")} />;
}

export default function UsagePage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Usage />
    </Suspense>
  );
}
