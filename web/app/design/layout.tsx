import type { ReactNode } from "react";
import { DesignLayout } from "@/components/DesignNav";

export default function Layout({ children }: { children: ReactNode }) {
  return <DesignLayout>{children}</DesignLayout>;
}
