"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

// 정적 내보내기라 서버 리다이렉트가 없다: 화면에서 스킬 목록으로 보낸다
export default function DesignIndex() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/design/skills/");
  }, [router]);
  return <p className="muted">불러오는 중…</p>;
}
