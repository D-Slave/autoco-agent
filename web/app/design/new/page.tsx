"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { NewDesignView } from "@/components/NewDesignView";

function NewDesign() {
  const params = useSearchParams();
  const rerun = params.get("rerun");
  return <NewDesignView key={rerun ?? "new"} rerunId={rerun} />;
}

export default function NewDesignPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <NewDesign />
    </Suspense>
  );
}
