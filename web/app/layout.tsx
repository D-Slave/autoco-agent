import type { ReactNode } from "react";

export const metadata = {
  title: "autoco-agent",
  description: "Local node-based development automation",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <body>{children}</body>
    </html>
  );
}
