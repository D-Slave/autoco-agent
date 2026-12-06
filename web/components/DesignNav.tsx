"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { GuardedLink } from "@/components/AppShell";

const ITEMS: { href: string; label: string; match: (path: string) => boolean }[] = [
  { href: "/design/new/", label: "새 설계", match: (p) => p === "/design" || p.startsWith("/design/new") },
  { href: "/design/runs/", label: "설계 기록", match: (p) => p.startsWith("/design/runs") },
  { href: "/design/skills/", label: "스킬", match: (p) => p.startsWith("/design/skills") },
  { href: "/design/settings/", label: "기본값", match: (p) => p.startsWith("/design/settings") },
];

/** 설계 하위 메뉴(왼쪽, 좁은 화면에서는 위쪽 탭). */
export function DesignLayout({ children }: { children: ReactNode }) {
  const pathname = (usePathname() ?? "/design/").replace(/\/+$/, "") || "/";
  return (
    <div className="design-layout">
      <nav className="design-nav" aria-label="설계 메뉴">
        {ITEMS.map((item) => {
          const active = item.match(pathname);
          return (
            <GuardedLink key={item.href} href={item.href} className={active ? "design-nav-link active" : "design-nav-link"}>
              {item.label}
            </GuardedLink>
          );
        })}
      </nav>
      <div className="design-body">{children}</div>
    </div>
  );
}
