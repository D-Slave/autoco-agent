"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

// 설계 기록은 실행 탭으로 옮겼다: 예전 주소는 그리로 보낸다
export default function DesignRunsPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/runs/?view=design");
  }, [router]);
  return <p className="muted">불러오는 중…</p>;
}
