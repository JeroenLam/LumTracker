import { useId, useState, type ReactNode } from "react";
import { useIsMobile } from "@/ui/useUiMode";

interface Props {
  /** Id of the heading (the section is labelled by it). */
  id: string;
  title: ReactNode;
  /** Desktop only: classes of the plain `<section>`. */
  className?: string;
  /** Mobile only: whether the accordion starts open. */
  defaultOpen?: boolean;
  /** Desktop only: classes of the heading. */
  headingClass?: string;
  /** Desktop only: extra content beside the heading (e.g. a select). */
  aside?: ReactNode;
  children: ReactNode;
}

/**
 * A titled page section. On desktop it is a plain heading above its content; in the mobile layout
 * it is an accordion (a full-width 48px header button that opens and closes the content).
 */
export function Section({ id, title, className = "space-y-2", defaultOpen = false, headingClass = "text-lg font-semibold", aside, children }: Props) {
  const mobile = useIsMobile();
  const [open, setOpen] = useState(defaultOpen);
  const panel = useId();

  if (!mobile) {
    return (
      <section aria-labelledby={id} className={className}>
        {aside ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id={id} className={headingClass}>
              {title}
            </h2>
            {aside}
          </div>
        ) : (
          <h2 id={id} className={headingClass}>
            {title}
          </h2>
        )}
        {children}
      </section>
    );
  }

  return (
    <section
      aria-labelledby={id}
      className="overflow-hidden rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
    >
      <h2 id={id} className="text-base font-semibold">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panel}
          onClick={() => setOpen((v) => !v)}
          className="flex min-h-12 w-full items-center justify-between gap-2 px-4 text-left"
        >
          <span className="min-w-0">{title}</span>
          <svg
            aria-hidden="true"
            viewBox="0 0 20 20"
            className={`h-4 w-4 shrink-0 fill-current transition-transform ${open ? "rotate-90" : ""}`}
          >
            <path d="M7 4l6 6-6 6-1.4-1.4L10.2 10 5.6 5.4z" />
          </svg>
        </button>
      </h2>
      <div id={panel} hidden={!open} className="space-y-3 px-4 pb-4 [&_button]:min-h-11 [&_input:not([type=checkbox])]:min-h-11 [&_select]:min-h-11 [&_textarea]:min-h-11">
        {aside}
        {children}
      </div>
    </section>
  );
}
