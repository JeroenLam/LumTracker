import { useState, type FormEvent } from "react";
import { errorMessage } from "@/api/client";
import { duplicateMediaId, useCreateManualBook } from "./api";
import { BookField, DuplicateNotice, FormError, primaryClass, secondaryClass } from "./bookFields";
import {
  EMPTY_MANUAL_BOOK,
  validateManualBook,
  type ManualBookErrors,
  type ManualBookField,
  type ManualBookFields,
} from "./manualBook";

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
  ) => (
    <BookField
      id={`mb-${key}`}
      label={label}
      value={f[key]}
      onChange={(value) => setF((prev) => ({ ...prev, [key]: value }))}
      error={errors[key]}
      rows={key === "description" ? 4 : 2}
      {...options}
    />
  );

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

      {duplicate !== null && <DuplicateNotice mediaId={duplicate} />}
      {create.isError && duplicate === null && (
        <FormError message={errorMessage(create.error, "Could not add the book")} />
      )}

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={create.isPending} className={primaryClass}>
          {create.isPending ? "Adding..." : "Add book"}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className={secondaryClass}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
