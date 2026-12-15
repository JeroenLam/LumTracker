import { useState, type ChangeEvent, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { errorMessage } from "@/api/client";
import { useModulePath } from "@/modules/useCurrentModule";
import { duplicateMediaId, useCreateManualBook } from "./api";
import {
  EMPTY_MANUAL_BOOK,
  validateManualBook,
  type ManualBookErrors,
  type ManualBookField,
  type ManualBookFields,
} from "./manualBook";

const input =
  "min-h-11 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-base dark:border-slate-700 dark:bg-slate-900";
const primary =
  "inline-flex min-h-11 items-center justify-center rounded-md bg-brand-600 px-4 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500";
const secondary =
  "inline-flex min-h-11 items-center justify-center rounded-md border border-slate-300 px-4 text-sm font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800";
const hint = "text-sm text-slate-600 dark:text-slate-400";

interface Props {
  /** Prefills the title (the search text the user could not find). */
  initialTitle?: string;
  /** Called with the new book's id and any warnings (for example a cover that was not saved). */
  onCreated: (mediaId: number, warnings: string[]) => void;
  onCancel?: () => void;
}

/**
 * Add a book no provider knows: title required, everything else optional. The checks mirror the
 * server's (`POST /api/media/manual`) and use its messages. A duplicate ISBN offers the existing
 * book instead of creating a second one.
 */
export function ManualBookForm({ initialTitle = "", onCreated, onCancel }: Props) {
  const [f, setF] = useState<ManualBookFields>({ ...EMPTY_MANUAL_BOOK, title: initialTitle });
  const [errors, setErrors] = useState<ManualBookErrors>({});
  const create = useCreateManualBook();
  const mp = useModulePath();
  const duplicate = duplicateMediaId(create.error);

  function submit(e: FormEvent) {
    e.preventDefault();
    const checked = validateManualBook(f);
    setErrors(checked.errors ?? {});
    if (!checked.body) return;
    create.mutate(checked.body, { onSuccess: (r) => onCreated(r.id, r.warnings) });
  }

  const field = (
    key: ManualBookField,
    label: string,
    options: {
      help?: string;
      required?: boolean;
      textarea?: boolean;
      type?: string;
      inputMode?: "numeric" | "text" | "url";
      maxLength?: number;
    } = {},
  ): ReactNode => {
    const helpId = `mb-${key}-help`;
    const errorId = `mb-${key}-error`;
    const describedBy = [options.help ? helpId : null, errors[key] ? errorId : null].filter(Boolean).join(" ");
    const common = {
      id: `mb-${key}`,
      value: f[key],
      onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
        setF((prev) => ({ ...prev, [key]: e.target.value })),
      "aria-required": options.required ? true : undefined,
      "aria-invalid": errors[key] ? true : undefined,
      "aria-describedby": describedBy || undefined,
      maxLength: options.maxLength,
      className: input,
    };
    return (
      <div className="flex flex-col gap-1 text-sm">
        <label htmlFor={`mb-${key}`} className="font-medium">
          {label}
          {options.required && <span className="font-normal text-slate-500"> (required)</span>}
        </label>
        {options.textarea ? (
          <textarea rows={key === "description" ? 4 : 2} {...common} />
        ) : (
          <input type={options.type ?? "text"} inputMode={options.inputMode} {...common} />
        )}
        {options.help && (
          <p id={helpId} className={hint}>
            {options.help}
          </p>
        )}
        {errors[key] && (
          <p id={errorId} className="text-red-700 dark:text-red-300">
            {errors[key]}
          </p>
        )}
      </div>
    );
  };

  return (
    <form onSubmit={submit} aria-label="Add a book manually" className="space-y-4" noValidate>
      {field("title", "Title", { required: true, help: "As printed on the title page.", maxLength: 512 })}
      {field("subtitle", "Subtitle", { help: "Optional. Shown under the title.", maxLength: 512 })}
      {field("authors", "Authors", {
        textarea: true,
        help: "Optional. One name per line, as you would write it (Frank Herbert).",
      })}
      <div className="grid gap-4 sm:grid-cols-2">
        {field("publisher", "Publisher", { help: "Optional.", maxLength: 256 })}
        {field("year", "Year", { help: "Optional. The year it was published.", inputMode: "numeric" })}
        {field("language", "Language", { help: "Optional. A short code such as en, fr or pt-BR." })}
        {field("pageCount", "Page count", {
          help: "Optional. Leave it empty when you do not know it; progress is then free.",
          inputMode: "numeric",
        })}
      </div>
      {field("edition", "Edition", { help: "Optional. For example 2nd ed., hardcover.", maxLength: 256 })}
      {field("description", "Description", { textarea: true, help: "Optional.", maxLength: 20000 })}
      {field("coverUrl", "Cover image URL", {
        type: "url",
        inputMode: "url",
        help: "Optional. A link to a picture of the cover (http or https). LumTracker keeps a copy.",
      })}
      <div className="grid gap-4 sm:grid-cols-2">
        {field("isbn10", "ISBN-10", { help: "Optional. Hyphens and spaces are fine." })}
        {field("isbn13", "ISBN-13", { help: "Optional. Hyphens and spaces are fine." })}
      </div>

      {duplicate !== null && (
        <div role="alert" className="space-y-2 rounded-md bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          <p>A book with this ISBN is already in LumTracker, so it was not added again.</p>
          <Link
            to={mp(`/media/${duplicate}`)}
            className="inline-flex min-h-11 items-center font-medium text-brand-600 underline dark:text-brand-500"
          >
            Open the existing book
          </Link>
        </div>
      )}
      {create.isError && duplicate === null && (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {errorMessage(create.error, "Could not add the book")}
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={create.isPending} className={primary}>
          {create.isPending ? "Adding..." : "Add book"}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className={secondary}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
