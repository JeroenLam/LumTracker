import { useEffect, useId, useRef, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { CloseIcon } from "@/layout/icons";
import { isTouchFirst, subscribeDetection } from "@/ui/detect";

interface Props {
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** `bottom` slides up and covers part of the screen; `full` covers all of it (forms). */
  variant?: "bottom" | "full";
}

/**
 * A modal sheet for the mobile layout: filters and menus (`bottom`) or whole forms (`full`).
 * Closes on Escape, on the backdrop and with the close button; honours the safe-area insets and
 * sizes itself in `dvh` so the on-screen keyboard does not shift it.
 */
export function Sheet({ title, onClose, children, variant = "bottom" }: Props) {
  const titleId = useId();
  const closeButton = useRef<HTMLButtonElement>(null);
  // On a touch device the sheet spans the whole width, also when the page is laid out wider
  // ("Desktop site" mode, small display size); the 480px cap is for a forced mobile layout on a
  // mouse-driven desktop window.
  const phone = useSyncExternalStore(subscribeDetection, isTouchFirst, () => false);

  useEffect(() => {
    closeButton.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const size =
    variant === "full"
      ? "h-dvh w-full"
      : "max-h-[85dvh] w-full rounded-t-2xl border-t border-slate-200 dark:border-slate-700";

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end justify-center">
      <div data-testid="sheet-backdrop" aria-hidden="true" onClick={onClose} className="absolute inset-0 bg-black/50" />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className={`relative flex ${phone ? "" : "max-w-[480px]"} flex-col bg-white text-slate-900 shadow-xl dark:bg-slate-900 dark:text-slate-100 ${size}`}
      >
        <div className="flex items-center gap-2 border-b border-slate-200 pl-4 pr-2 pt-[env(safe-area-inset-top)] dark:border-slate-800">
          <h2 id={titleId} className="min-w-0 flex-1 truncate py-3 text-base font-semibold">
            {title}
          </h2>
          <button
            ref={closeButton}
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="flex size-11 items-center justify-center rounded-md hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <CloseIcon />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 pb-[calc(1rem+env(safe-area-inset-bottom))]">
          {children}
        </div>
      </div>
    </div>,
    document.body,
  );
}
