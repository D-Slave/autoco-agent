"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { DesignRunsView } from "@/components/DesignRunsView";
import { RunList, RunsTabs } from "@/components/RunList";

function Runs() {
  const params = useSearchParams();
  const design = params.get("view") === "design";
  return (
    <>
      <RunsTabs design={design} />
      {design ? (
        <DesignRunsView />
      ) : (
        <RunList flowId={params.get("flowId")} status={params.get("status")} period={params.get("period")} />
      )}
    </>
  );
}

export default function RunsPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Runs />
    </Suspense>
  );
}
