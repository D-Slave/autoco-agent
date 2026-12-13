"use client";

import { RepoHome, RepoLayout } from "@/components/RepoLayout";

/** 첫 화면: 레포 작업 공간(마지막에 본 레포의 이슈 목록으로 간다). */
export default function HomePage() {
  return (
    <RepoLayout>
      <RepoHome />
    </RepoLayout>
  );
}
