import type { Schema } from "@/api/client";
import type { MediaDetail } from "./api";
import {
  authorList,
  cleanIsbn,
  type ManualBookField,
  type ManualBookFields,
} from "./manualBook";

export type BookEditBody = Schema["BookPatch"];

/** The name a form field pins and resets by (`cover_url` is pinned as `cover`). */
export const PIN_OF: Record<ManualBookField, string> = {
  title: "title",
  subtitle: "subtitle",
  authors: "authors",
  publisher: "publisher",
  year: "year",
  language: "language",
  edition: "edition",
  pageCount: "page_count",
  description: "description",
  coverUrl: "cover",
  isbn10: "isbn10",
  isbn13: "isbn13",
};

/** The request field a form field is sent as, for the server's validation messages (`loc`). */
const REQUEST_FIELD_OF: Record<string, ManualBookField> = {
  title: "title",
  subtitle: "subtitle",
  authors: "authors",
  publisher: "publisher",
  year: "year",
  language: "language",
  edition: "edition",
  page_count: "pageCount",
  description: "description",
  cover_url: "coverUrl",
  isbn10: "isbn10",
  isbn13: "isbn13",
};

/** A form field for a `422` validation message; `null` when the server named no known field. */
export function formFieldOfLoc(loc: unknown): ManualBookField | null {
  if (!Array.isArray(loc)) return null;
  const last = loc[loc.length - 1];
  return typeof last === "string" ? (REQUEST_FIELD_OF[last] ?? null) : null;
}

const text = (s: string | null | undefined) => (s ?? "").trim();

/** The form as the book stands now (what a field shows before the user types). */
export function bookFieldsOf(media: MediaDetail): ManualBookFields {
  const isbn = (provider: string) => media.external_ids.find((x) => x.provider === provider)?.external_id ?? "";
  return {
    title: media.title,
    subtitle: media.subtitle ?? "",
    authors: media.credits.filter((c) => c.role === "author").map((c) => c.name).join("\n"),
    publisher: media.publisher ?? "",
    year: media.start_date ? media.start_date.slice(0, 4) : "",
    language: media.language ?? "",
    edition: media.edition ?? "",
    pageCount: media.unit_count != null ? String(media.unit_count) : "",
    description: media.description ?? "",
    coverUrl: "",
    isbn10: isbn("isbn10"),
    isbn13: isbn("isbn13"),
  };
}

/** The value one field holds in a book (the cover is not shown as a URL, so it is never prefilled). */
export function fieldValueOf(media: MediaDetail, key: ManualBookField): string {
  return bookFieldsOf(media)[key];
}

/** Whether the book has a cover the user could remove. */
export function hasCover(media: MediaDetail): boolean {
  return media.images.some((i) => i.kind === "cover");
}

/**
 * The request body for the fields the user changed: an unchanged field is left out (so it is not
 * pinned), a cleared clearable field is sent as `null`. ISBNs go as a pair when either changed.
 */
export function bookEditBody(
  media: MediaDetail,
  form: ManualBookFields,
  options: { removeCover?: boolean } = {},
): BookEditBody {
  const base = bookFieldsOf(media);
  const body: BookEditBody = {};

  if (text(form.title) !== text(base.title)) body.title = form.title.trim();
  if (text(form.subtitle) !== text(base.subtitle)) body.subtitle = text(form.subtitle) || null;
  if (text(form.publisher) !== text(base.publisher)) body.publisher = text(form.publisher) || null;
  if (text(form.edition) !== text(base.edition)) body.edition = text(form.edition) || null;
  if (text(form.description) !== text(base.description)) body.description = text(form.description) || null;
  if (text(form.language).toLowerCase() !== text(base.language).toLowerCase()) {
    body.language = text(form.language).toLowerCase() || null;
  }
  if (text(form.year) !== text(base.year)) body.year = text(form.year) === "" ? null : Number(text(form.year));
  if (text(form.pageCount) !== text(base.pageCount)) {
    body.page_count = text(form.pageCount) === "" ? null : Number(text(form.pageCount));
  }

  // Authors are a set of names: the order in the form is not a change.
  const names = (t: string) => authorList(t).map((n) => n.toLowerCase()).sort();
  if (names(form.authors).join("\n") !== names(base.authors).join("\n")) body.authors = authorList(form.authors);

  // Either ISBN changed: send the pair as the form holds it (the server rewrites the pair from it).
  const isbnChanged =
    cleanIsbn(form.isbn10) !== cleanIsbn(base.isbn10) || cleanIsbn(form.isbn13) !== cleanIsbn(base.isbn13);
  if (isbnChanged) {
    body.isbn10 = cleanIsbn(form.isbn10) || null;
    body.isbn13 = cleanIsbn(form.isbn13) || null;
  }

  if (options.removeCover && hasCover(media)) body.cover_url = null;
  else if (text(form.coverUrl) !== "") body.cover_url = text(form.coverUrl);

  return body;
}
