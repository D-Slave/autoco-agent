"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, type MouseEvent, type ReactNode } from "react";
import { SessionProvider, useApi } from "@/components/SessionProvider";
import { UpdateBanner } from "@/components/UpdateView";
import { useInterval, useLoad } from "@/lib/hooks";
import { confirmLeave } from "@/lib/leaveGuard";
import type { AppInfo, RunPage } from "@/lib/types";

/** 화면 안 이동 링크. 저장하지 않은 변경이 있으면 먼저 묻는다. */
export function GuardedLink({
  href,
  className,
  children,
  testId,
}: {
  href: string;
  className?: string;
  children: ReactNode;
  testId?: string;
}) {
  const onClick = (event: MouseEvent<HTMLAnchorElement>) => {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
    if (!confirmLeave()) event.preventDefault();
  };
  return (
    <Link href={href} className={className} onClick={onClick} data-testid={testId}>
      {children}
    </Link>
  );
}

const NAV: { href: string; label: string; match: (path: string) => boolean }[] = [
  { href: "/repos/", label: "레포", match: (p) => p === "/" || p.startsWith("/repos") },
  { href: "/runs/", label: "실행", match: (p) => p.startsWith("/runs") },
  { href: "/flows/", label: "흐름", match: (p) => p.startsWith("/flows") },
  { href: "/design/skills/", label: "스킬", match: (p) => p.startsWith("/design") },
  { href: "/usage/", label: "사용량", match: (p) => p.startsWith("/usage") },
  { href: "/notifications/", label: "알림", match: (p) => p.startsWith("/notifications") },
  { href: "/environment/", label: "환경 점검", match: (p) => p.startsWith("/environment") },
];

const WAITING_PATH = "/api/runs?status=WAITING_HUMAN&limit=200";
const TITLE_PREFIX = /^\(\d+\+?\) /;

/** 탭 제목 앞에 승인 대기 실행 수를 붙인다(P2 설계 3.3, 브라우저 알림 권한은 묻지 않는다). */
export function titleWithWaiting(title: string, count: number, more: boolean): string {
  const base = title.replace(TITLE_PREFIX, "");
  return count > 0 ? `(${count}${more ? "+" : ""}) ${base}` : base;
}

function WaitingTitle() {
  const api = useApi();
  const pathname = usePathname();
  const waiting = useLoad("waiting-runs", () => api.get<RunPage>(WAITING_PATH));
  useInterval(waiting.reload, 15_000);
  const count = waiting.data?.runs.length ?? 0;
  const more = Boolean(waiting.data?.nextCursor);
  useEffect(() => {
    document.title = titleWithWaiting(document.title, count, more);
  }, [count, more, pathname]);
  return null;
}

function Nav() {
  const pathname = usePathname() ?? "/";
  return (
    <header className="topbar">
      <GuardedLink href="/" className="brand">
        autoco-agent
      </GuardedLink>
      <nav aria-label="주 메뉴">
        {NAV.map((item) => (
          <GuardedLink
            key={item.href}
            href={item.href}
            className={item.match(pathname) ? "nav-link active" : "nav-link"}
          >
            {item.label}
          </GuardedLink>
        ))}
      </nav>
    </header>
  );
}

/** 화면 아래 버전 글. git clone이면 개발용임을 덧붙인다. */
export function versionText(app: AppInfo): string {
  return app.install === "git" ? `autoco-agent ${app.version} (개발용 git 체크아웃)` : `autoco-agent ${app.version}`;
}

function Footer() {
  const api = useApi();
  const app = useLoad("app-info", () => api.get<AppInfo>("/api/app"));
  if (!app.data) return null;
  return (
    <footer className="app-footer" data-testid="app-version">
      {versionText(app.data)}
    </footer>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <WaitingTitle />
      <Nav />
      <div className="page">
        <UpdateBanner />
        {children}
      </div>
      <Footer />
    </SessionProvider>
  );
}
