import { useState, type FormEvent, type ReactNode } from "react";
import { ApiError, errorMessage } from "@/api/client";
import { useIsMobile } from "@/ui/useUiMode";
import {
  BookField,
  DuplicateNotice,
  FormError,
  errorClass,
  hintClass,
  inputClass,
  primaryClass,
  secondaryClass,
} from "./bookFields";
import {
  duplicateMediaId,
  useEditBook,
  useResetBookField,
  type MediaDetail,
} from "./api";
import { PIN_OF, bookEditBody, bookFieldsOf, fieldValueOf, formFieldOfLoc, hasCover } from "./bookEdit";
import { checkManualBookFields, type ManualBookErrors, type ManualBookField, type ManualBookFields } from "./manualBook";

interface Props {
  media: MediaDetail;
  onClose: () => void;
}

/** The server's `422` for a body: per-field messages (`detail` list) or one message (`detail` text). */
function validationErrors(body: unknown): { field: ManualBookField; message: string }[] {
  const detail = (body as { detail?: unknown } | undefined)?.detail;
  if (!Array.isArray(detail)) return [];
  return detail.flatMap((item: { loc?: unknown; msg?: unknown }) => {
    const field = formFieldOfLoc(item.loc);
    return field && typeof item.msg === "string" ? [{ field, message: item.msg }] : [];
  });
}

const editedMark = (
  <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900 dark:bg-amber-900/60 dark:text-amber-100">
    edited
  </span>
);

/**
 * Edit every field of a book (`PATCH /api/media/{id}/book`). Prefilled from the book; only the
 * fields the user changed are sent. Provider-sourced books show an *edited* mark on pinned fields,
 * with a "Reset to provider data" action; a book added by hand has no provider, so it has neither.
 */
export function EditBookForm({ media, onClose }: Props) {
  const [f, setF] = useState<ManualBookFields>(() => bookFieldsOf(media));
  const [removeCover, setRemoveCover] = useState(false);
  const [errors, setErrors] = useState<ManualBookErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [duplicate, setDuplicate] = useState<number | null>(null);
  const [resetFailure, setResetFailure] = useState<{ field: ManualBookField; message: string } | null>(null);
  const save = useEditBook(media.id);
  const reset = useResetBookField(media.id);
  const mobile = useIsMobile();
  const manual = media.source === "manual";
  const pinned = new Set(media.pinned_fields ?? []);
  const isEdited = (key: ManualBookField) => !manual && pinned.has(PIN_OF[key]);

  function set(key: ManualBookField, value: string) {
    setF((prev) => ({ ...prev, [key]: value }));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setDuplicate(null);
    const checked = checkManualBookFields(f);
    setErrors(checked);
    if (Object.keys(checked).length > 0) return;
    const body = bookEditBody(media, f, { removeCover });
    if (Object.keys(body).length === 0) {
      onClose();
      return;
    }
    save.mutate(body, {
      onSuccess: () => onClose(),
      onError: (error) => {
        // The form stays open with what the user typed; every refusal changed nothing on the server.
        const existing = duplicateMediaId(error);
        if (existing !== null) {
          setDuplicate(existing);
          return;
        }
        if (error instanceof ApiError && error.status === 422) {
          const fields = validationErrors(error.body);
          if (fields.length > 0) {
            setErrors((prev) => ({ ...prev, ...Object.fromEntries(fields.map((x) => [x.field, x.message])) }));
            return;
          }
          // A cover that cannot be saved is a 422 with the reason, shown next to the cover field.
          if (body.cover_url !== undefined) {
            setErrors((prev) => ({ ...prev, coverUrl: errorMessage(error) }));
            return;
          }
        }
        setFormError(errorMessage(error, "Could not save the changes"));
      },
    });
  }

  function resetField(key: ManualBookField) {
    setResetFailure(null);
    reset.mutate(PIN_OF[key], {
      // The field shows the value the providers give now, and the pin is gone.
      onSuccess: (updated) => setF((prev) => ({ ...prev, [key]: fieldValueOf(updated, key) })),
      onError: (error) => setResetFailure({ field: key, message: errorMessage(error, "Could not reset the field") }),
    });
  }

  /** The edited mark and the reset action of a field; none for a book added by hand. */
  const aside = (key: ManualBookField, label: string): ReactNode => {
    if (!isEdited(key)) return null;
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        {editedMark}
        <button
          type="button"
          disabled={reset.isPending}
          onClick={() => resetField(key)}
          className="min-h-11 text-xs font-medium text-brand-600 underline disabled:opacity-60 dark:text-brand-500"
        >
          Reset to provider data{" "}
          <span className="sr-only">for {label}</span>
        </button>
      </span>
    );
  };
  const errorFor = (key: ManualBookField) =>
    errors[key] ?? (resetFailure?.field === key ? resetFailure.message : undefined);

  const field = (
    key: ManualBookField,
    label: string,
    options: { help?: string; required?: boolean; textarea?: boolean; type?: string; inputMode?: "numeric" | "text" | "url"; maxLength?: number; disabled?: boolean } = {},
  ) => (
    <BookField
      id={`eb-${key}`}
      label={label}
      value={f[key]}
      onChange={(value) => set(key, value)}
      error={errorFor(key)}
      aside={aside(key, label)}
      rows={key === "description" ? 4 : 2}
      {...options}
    />
  );

  // Author rows: one input per name, each with its own remove button (full-width, touch-sized).
  const authorRows = f.authors.split("\n");
  const setAuthorRows = (rows: string[]) => setF((prev) => ({ ...prev, authors: rows.join("\n") }));

  return (
    <form onSubmit={submit} aria-label="Edit book details" className="space-y-5" noValidate>
      {manual ? (
        <p className={hintClass} data-testid="manual-hint">
          This book was added by hand, so there are no provider values to reset its fields to. Edit the fields
          directly; the changes are kept.
        </p>
      ) : (
        <p className={hintClass}>
          A field you change is marked as edited, and the provider refreshes keep your value. Reset it to take the
          provider value again.
        </p>
      )}

      <fieldset className="space-y-2 text-sm">
        <legend className="mb-1 flex flex-wrap items-center gap-x-2 gap-y-1 font-medium">
          Authors
          {aside("authors", "Authors")}
        </legend>
        <p id="eb-authors-help" className={hintClass}>
          One name per row, as you would write it. An empty row is dropped.
        </p>
        {authorRows.map((name, i) => (
          <div key={i} className="flex gap-2">
            <input
              aria-label={`Author ${i + 1}`}
              value={name}
              onChange={(e) => setAuthorRows(authorRows.map((x, j) => (j === i ? e.target.value : x)))}
              aria-invalid={errors.authors ? true : undefined}
              aria-describedby={errors.authors ? "eb-authors-error" : "eb-authors-help"}
              maxLength={256}
              className={inputClass}
            />
            <button
              type="button"
              aria-label={`Remove author ${i + 1}`}
              onClick={() => setAuthorRows(authorRows.length > 1 ? authorRows.filter((_, j) => j !== i) : [""])}
              className={`${secondaryClass} shrink-0`}
            >
              Remove
            </button>
          </div>
        ))}
        <button type="button" onClick={() => setAuthorRows([...authorRows, ""])} className={secondaryClass}>
          Add author
        </button>
        {errors.authors && (
          <p id="eb-authors-error" className={errorClass}>
            {errors.authors}
          </p>
        )}
      </fieldset>

      {field("title", "Title", { required: true, maxLength: 512 })}
      {field("subtitle", "Subtitle", { maxLength: 512 })}
      <div className="grid gap-4 sm:grid-cols-2">
        {field("publisher", "Publisher", { maxLength: 256 })}
        {field("year", "Year", { help: "The year it was published.", inputMode: "numeric" })}
        {field("language", "Language", { help: "A short code such as en, fr or pt-BR." })}
        {field("pageCount", "Page count", { help: "Empty when unknown.", inputMode: "numeric" })}
      </div>
      {field("edition", "Edition", { maxLength: 256 })}
      {field("description", "Description", { textarea: true, maxLength: 20000 })}
      <div className="space-y-2">
        {field("coverUrl", "Cover image URL", {
          type: "url",
          inputMode: "url",
          disabled: removeCover,
          help: hasCover(media)
            ? "Enter a new picture (http or https) to replace the cover. LumTracker keeps a copy."
            : "A link to a picture of the cover (http or https). LumTracker keeps a copy.",
        })}
        {hasCover(media) && (
          <label className="flex min-h-11 items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={removeCover}
              onChange={(e) => setRemoveCover(e.target.checked)}
              className="size-5"
            />
            Remove the current cover
          </label>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        {field("isbn10", "ISBN-10", { help: "Hyphens and spaces are fine. Changing one ISBN sets the other." })}
        {field("isbn13", "ISBN-13", { help: "Hyphens and spaces are fine. Changing one ISBN sets the other." })}
      </div>

      {duplicate !== null && <DuplicateNotice mediaId={duplicate} />}
      {formError && <FormError message={formError} />}

      <div
        className={`flex flex-wrap gap-2 ${
          mobile ? "sticky bottom-0 -mx-4 -mb-4 border-t border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900" : ""
        }`}
      >
        <button type="submit" disabled={save.isPending} className={primaryClass}>
          {save.isPending ? "Saving..." : "Save changes"}
        </button>
        <button type="button" onClick={onClose} className={secondaryClass}>
          Cancel
        </button>
      </div>
    </form>
  );
}
