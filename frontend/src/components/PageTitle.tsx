import type { ReactNode } from "react";
import { useIsMobile } from "@/ui/useUiMode";

/** A page's `<h1>`. The mobile top bar already shows the title, so there it is only for screen readers. */
export function PageTitle({ children }: { children: ReactNode }) {
  const mobile = useIsMobile();
  return <h1 className={mobile ? "sr-only" : "text-2xl font-semibold"}>{children}</h1>;
}
