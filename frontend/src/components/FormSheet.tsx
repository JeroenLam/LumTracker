import type { ReactNode } from "react";
import { useIsMobile } from "@/ui/useUiMode";
import { Sheet } from "./Sheet";

/** Shows a form inline on desktop and as a full-screen sheet in the mobile layout. */
export function FormSheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const mobile = useIsMobile();
  if (!mobile) return <>{children}</>;
  return (
    <Sheet title={title} onClose={onClose} variant="full">
      {children}
    </Sheet>
  );
}
