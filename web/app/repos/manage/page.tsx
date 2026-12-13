"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ReposView } from "@/components/ReposView";

function Manage() {
  const add = useSearchParams().get("add") === "1";
  return <ReposView key={add ? "add" : "list"} startAdding={add} />;
}

export default function ReposManagePage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Manage />
    </Suspense>
  );
}
