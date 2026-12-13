"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Notice } from "@/components/common";
import { RepoIssuesView } from "@/components/RepoIssuesView";

function Detail() {
  const id = useSearchParams().get("id");
  if (!id) return <Notice tone="warn">레포 id가 없습니다.</Notice>;
  return <RepoIssuesView key={id} repoId={id} />;
}

export default function RepoIssuesPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Detail />
    </Suspense>
  );
}
