"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { SkillDetailView } from "@/components/SkillDetailView";

function Detail() {
  const params = useSearchParams();
  const id = params.get("id");
  return <SkillDetailView key={id ?? ""} id={id} />;
}

export default function SkillDetailPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Detail />
    </Suspense>
  );
}
