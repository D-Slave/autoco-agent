import type { ReactNode } from "react";
import { RepoLayout } from "@/components/RepoLayout";

export default function Layout({ children }: { children: ReactNode }) {
  return <RepoLayout>{children}</RepoLayout>;
}
