import type { Schema } from "@/api/client";

/** What the form holds: every field as text, as typed. */
export interface ManualBookFields {
  title: string;
  subtitle: string;
  authors: string; // one name per line
  publisher: string;
  year: string;
  language: string;
  edition: string;
  pageCount: string;
  description: string;
  coverUrl: string;
  isbn10: string;
  isbn13: string;
}

export type ManualBookField = keyof ManualBookFields;

export const EMPTY_MANUAL_BOOK: ManualBookFields = {
  title: "",
  subtitle: "",
  authors: "",
  publisher: "",
  year: "",
  language: "",
  edition: "",
  pageCount: "",
  description: "",
  coverUrl: "",
  isbn10: "",
  isbn13: "",
};

export type ManualBookErrors = Partial<Record<ManualBookField, string>>;

/** The same limits the server enforces (`media_api/manual.py`); messages match its wording. */
export const MAX_AUTHORS = 20;

/** Bare ISBN digits with a final X upper-cased, the way the server cleans a typed number. */
export function cleanIsbn(raw: string): string {
  return raw
    .trim()
    .replace(/^isbn[-: ]*(?:1[03][-: ]*)?/i, "")
    .replace(/[\s-]+/g, "")
    .toUpperCase();
}

function isbn10CheckOk(s: string): boolean {
  const sum = [...s.slice(0, 9)].reduce((acc, c, i) => acc + (10 - i) * Number(c), 0);
  const check = (11 - (sum % 11)) % 11;
  return s[9] === (check === 10 ? "X" : String(check));
}

function isbn13CheckOk(s: string): boolean {
  const total = [...s.slice(0, 12)].reduce((acc, c, i) => acc + Number(c) * (i % 2 === 0 ? 1 : 3), 0);
  return s[12] === String((10 - (total % 10)) % 10);
}

/** The ISBN-13 of a valid ISBN-10 (prefix 978 and a new check digit). */
export function isbn13FromIsbn10(isbn10: string): string {
  const core = `978${isbn10.slice(0, 9)}`;
  const total = [...core].reduce((acc, c, i) => acc + Number(c) * (i % 2 === 0 ? 1 : 3), 0);
  return core + String((10 - (total % 10)) % 10);
}

/** The problem with an ISBN-10 or ISBN-13 typed in, or `null` when it is valid or blank. */
export function isbnProblem(raw: string, length: 10 | 13): string | null {
  if (raw.trim() === "") return null;
  const label = length === 10 ? "ISBN-10" : "ISBN-13";
  const s = cleanIsbn(raw);
  const shaped = length === 10 ? /^\d{9}[\dX]$/.test(s) : /^\d{13}$/.test(s);
  if (!shaped) {
    return `${label} must have ${length === 10 ? "10 digits (the last may be X)" : "13 digits"}.`;
  }
  const ok = length === 10 ? isbn10CheckOk(s) : isbn13CheckOk(s);
  return ok ? null : `${label} is not valid (the check digit is wrong).`;
}

const LANGUAGE = /^[a-z]{2,3}(?:-[a-z0-9]{2,8})*$/i;

export function isHttpUrl(raw: string): boolean {
  try {
    const url = new URL(raw);
    return (url.protocol === "http:" || url.protocol === "https:") && url.hostname !== "";
  } catch {
    return false;
  }
}

/** The authors as the server takes them: trimmed, blanks and repeats (any case) dropped. */
export function authorList(text: string): string[] {
  const seen = new Set<string>();
  const names: string[] = [];
  for (const line of text.split("\n")) {
    const name = line.trim().replace(/\s+/g, " ");
    if (!name || seen.has(name.toLowerCase())) continue;
    seen.add(name.toLowerCase());
    names.push(name);
  }
  return names;
}

const opt = (s: string): string | null => (s.trim() === "" ? null : s.trim());

/** The field errors of the form, the same checks the server makes (empty when all is well). */
export function checkManualBookFields(f: ManualBookFields): ManualBookErrors {
  const errors: ManualBookErrors = {};
  const title = f.title.trim();
  if (!title) errors.title = "A book needs a title.";
  else if (title.length > 512) errors.title = "A title can be at most 512 characters.";

  const authors = authorList(f.authors);
  if (authors.length > MAX_AUTHORS) errors.authors = `A book can list at most ${MAX_AUTHORS} authors.`;
  else if (authors.some((a) => a.length > 256)) errors.authors = "An author name can be at most 256 characters.";

  if (f.year.trim() !== "") {
    const n = Number(f.year.trim());
    if (!/^\d+$/.test(f.year.trim()) || n < 1 || n > 9999) errors.year = "Year must be a whole number between 1 and 9999.";
  }

  if (f.pageCount.trim() !== "") {
    const n = Number(f.pageCount.trim());
    if (!/^\d+$/.test(f.pageCount.trim()) || n < 1) errors.pageCount = "Page count must be a whole number of 1 or more.";
  }

  if (f.language.trim() !== "" && !LANGUAGE.test(f.language.trim())) {
    errors.language = "Language must be a short code such as en or pt-BR.";
  }
  if (f.coverUrl.trim() !== "" && !isHttpUrl(f.coverUrl.trim())) {
    errors.coverUrl = "The cover must be an http or https image URL.";
  }

  const isbn10Msg = isbnProblem(f.isbn10, 10);
  const isbn13Msg = isbnProblem(f.isbn13, 13);
  if (isbn10Msg) errors.isbn10 = isbn10Msg;
  if (isbn13Msg) errors.isbn13 = isbn13Msg;
  const isbn10 = isbn10Msg || f.isbn10.trim() === "" ? null : cleanIsbn(f.isbn10);
  const isbn13 = isbn13Msg || f.isbn13.trim() === "" ? null : cleanIsbn(f.isbn13);
  if (!isbn10Msg && !isbn13Msg && isbn10 && isbn13 && isbn13FromIsbn10(isbn10) !== isbn13) {
    errors.isbn13 = "The ISBN-10 and ISBN-13 are not the same edition.";
  }

  const long: [ManualBookField, number, string][] = [
    ["subtitle", 512, "A subtitle can be at most 512 characters."],
    ["publisher", 256, "A publisher can be at most 256 characters."],
    ["edition", 256, "An edition can be at most 256 characters."],
    ["description", 20000, "A description can be at most 20000 characters."],
  ];
  for (const [field, max, message] of long) {
    if (f[field].trim().length > max) errors[field] = message;
  }
  return errors;
}

/** Check the form. Returns the request body when everything is valid, else the messages. */
export function validateManualBook(
  f: ManualBookFields,
): { errors: ManualBookErrors; body: null } | { errors: null; body: Schema["ManualBookIn"] } {
  const errors = checkManualBookFields(f);
  if (Object.keys(errors).length > 0) return { errors, body: null };
  const isbn10 = f.isbn10.trim() === "" ? null : cleanIsbn(f.isbn10);
  const isbn13 = f.isbn13.trim() === "" ? null : cleanIsbn(f.isbn13);
  const pageCount = f.pageCount.trim() === "" ? null : Number(f.pageCount.trim());
  const year = f.year.trim() === "" ? null : Number(f.year.trim());
  return {
    errors: null,
    body: {
      media_type: "book",
      title: f.title.trim(),
      subtitle: opt(f.subtitle),
      authors: authorList(f.authors),
      publisher: opt(f.publisher),
      year,
      language: opt(f.language)?.toLowerCase() ?? null,
      edition: opt(f.edition),
      page_count: pageCount,
      description: opt(f.description),
      cover_url: opt(f.coverUrl),
      isbn10,
      isbn13,
    },
  };
}
