import type { ChangeEvent, ReactNode } from "react";
import { Link } from "react-router-dom";
import { useModulePath } from "@/modules/useCurrentModule";

export const inputClass =
  "min-h-11 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-base dark:border-slate-700 dark:bg-slate-900 disabled:opacity-60";
export const primaryClass =
  "inline-flex min-h-11 items-center justify-center rounded-md bg-brand-600 px-4 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500";
export const secondaryClass =
  "inline-flex min-h-11 items-center justify-center rounded-md border border-slate-300 px-4 text-sm font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800";
export const hintClass = "text-sm text-slate-600 dark:text-slate-400";
export const errorClass = "text-red-700 dark:text-red-300";

export interface BookFieldProps {
  /** The input's id; the help and error lines use `${id}-help` and `${id}-error`. */
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  required?: boolean;
  help?: string;
  textarea?: boolean;
  rows?: number;
  type?: string;
  inputMode?: "numeric" | "text" | "url";
  maxLength?: number;
  disabled?: boolean;
  /** Shown after the label (the edited mark, a reset action). */
  aside?: ReactNode;
}

/** One labelled field of a book form: help text and the message for a failed check. */
export function BookField({
  id,
  label,
  value,
  onChange,
  error,
  required,
  help,
  textarea,
  rows = 2,
  type,
  inputMode,
  maxLength,
  disabled,
  aside,
}: BookFieldProps) {
  const helpId = `${id}-help`;
  const errorId = `${id}-error`;
  const describedBy = [help ? helpId : null, error ? errorId : null].filter(Boolean).join(" ") || undefined;
  const common = {
    id,
    value,
    disabled,
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => onChange(e.target.value),
    "aria-required": required ? true : undefined,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": describedBy,
    maxLength,
    className: inputClass,
  };
  return (
    <div className="flex flex-col gap-1 text-sm">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <label htmlFor={id} className="font-medium">
          {label}
          {required && <span className="font-normal text-slate-500"> (required)</span>}
        </label>
        {aside}
      </div>
      {textarea ? (
        <textarea rows={rows} {...common} />
      ) : (
        <input type={type ?? "text"} inputMode={inputMode} {...common} />
      )}
      {help && (
        <p id={helpId} className={hintClass}>
          {help}
        </p>
      )}
      {error && (
        <p id={errorId} className={errorClass}>
          {error}
        </p>
      )}
    </div>
  );
}

/** The alert for a duplicate ISBN (`409`): names the existing book and links to it. */
export function DuplicateNotice({ mediaId }: { mediaId: number }) {
  const mp = useModulePath();
  return (
    <div role="alert" className="space-y-2 rounded-md bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
      <p>A book with this ISBN is already in LumTracker, so it was not added again.</p>
      <Link
        to={mp(`/media/${mediaId}`)}
        className="inline-flex min-h-11 items-center font-medium text-brand-600 underline dark:text-brand-500"
      >
        Open the existing book
      </Link>
    </div>
  );
}

/** A general form error (the server's message), shown above the buttons. */
export function FormError({ message }: { message: string }) {
  return (
    <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
      {message}
    </p>
  );
}
