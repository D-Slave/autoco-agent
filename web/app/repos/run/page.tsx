"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { issueEditHref } from "@/components/RepoLayout";

// 흐름 실행 편집은 이슈 화면 안으로 옮겼다: 예전 주소는 캔버스를 연 이슈 화면으로 보낸다
function Redirect() {
  const router = useRouter();
  const params = useSearchParams();
  useEffect(() => {
    const id = params.get("id") ?? "";
    const flow = params.get("flow");
    const number = Number(params.get("n"));
    if (!id || !Number.isInteger(number) || number <= 0) router.replace("/repos/");
    else if (flow) router.replace(issueEditHref(id, number, flow));
    else router.replace(`/repos/issue/?id=${encodeURIComponent(id)}&n=${number}`);
  }, [params, router]);
  return <p className="muted">불러오는 중…</p>;
}

export default function IssueRunPage() {
  return (
    <Suspense fallback={<p className="muted">불러오는 중…</p>}>
      <Redirect />
    </Suspense>
  );
}
