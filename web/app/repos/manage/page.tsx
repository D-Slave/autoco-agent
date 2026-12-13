"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ReposView } from "@/components/ReposView";

function Manage() {
  const params = useSearchParams();
  const add = params.get("add") === "1";
  const checks = params.get("checks");
  return <ReposView key={add ? "add" : `list:${checks ?? ""}`} startAdding={add} startChecks={checks} />;
}

export default function ReposManagePage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Manage />
    </Suspense>
  );
}
