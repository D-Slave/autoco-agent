"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { MouseEvent, ReactNode } from "react";
import { SessionProvider } from "@/components/SessionProvider";
import { confirmLeave } from "@/lib/leaveGuard";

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
  { href: "/", label: "흐름", match: (p) => p === "/" || p.startsWith("/flows") },
  { href: "/runs/", label: "실행", match: (p) => p.startsWith("/runs") },
  { href: "/usage/", label: "사용량", match: (p) => p.startsWith("/usage") },
  { href: "/design/new/", label: "설계", match: (p) => p.startsWith("/design") },
  { href: "/environment/", label: "환경 점검", match: (p) => p.startsWith("/environment") },
];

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

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <Nav />
      <div className="page">{children}</div>
    </SessionProvider>
  );
}
