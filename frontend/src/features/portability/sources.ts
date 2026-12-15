import type { Schema } from "@/api/client";

export type ImportSource = Schema["ImportSource"];
export type ConflictPolicy = "skip" | "overwrite" | "merge-newer-progress";

/** What the user picks first; `source` is what the backend is told. */
export type SourceChoice =
  | "mal"
  | "anilist-file"
  | "anilist-user"
  | "backup"
  | "bgg"
  | "goodreads"
  | "storygraph";

export interface SourceOption {
  id: SourceChoice;
  label: string;
  source: ImportSource;
  /** `file` shows a file picker, `username` a text box, `bgg` the BoardGameGeek form. */
  input: "file" | "username" | "bgg";
  accept?: string;
  hint: string;
}

export const SOURCES: readonly SourceOption[] = [
  {
    id: "mal",
    label: "MyAnimeList export (XML)",
    source: "mal",
    input: "file",
    accept: ".xml,.gz,application/xml,text/xml,application/gzip",
    hint: "The anime or manga list export from MyAnimeList (.xml or .xml.gz). Import each list separately.",
  },
  {
    id: "anilist-file",
    label: "AniList export (JSON file)",
    source: "anilist",
    input: "file",
    accept: ".json,.gz,application/json",
    hint: "A JSON export of your AniList list (a MediaListCollection response).",
  },
  {
    id: "anilist-user",
    label: "AniList username",
    source: "anilist",
    input: "username",
    hint: "Reads the public anime and manga lists of this AniList user.",
  },
  {
    id: "backup",
    label: "LumTracker backup (JSON)",
    source: "backup",
    input: "file",
    accept: ".json,.gz,application/json",
    hint: "A backup downloaded from this page. Restores scores, dates, notes and consumed episodes.",
  },
  {
    id: "bgg",
    label: "BoardGameGeek (games and plays)",
    source: "bgg",
    input: "bgg",
    hint: "Imports the owned games and the logged plays of a BoardGameGeek user into Games.",
  },
  {
    id: "goodreads",
    label: "Goodreads library (CSV)",
    source: "goodreads",
    input: "file",
    accept: ".csv,.gz,text/csv,application/gzip",
    hint: "On Goodreads, open My Books, then Import and export, and choose Export Library. Goodreads prepares the CSV; download it from the same page when it is ready. Shelves become statuses, ratings and read dates carry over, and the reviews become notes.",
  },
  {
    id: "storygraph",
    label: "StoryGraph library (CSV)",
    source: "storygraph",
    input: "file",
    accept: ".csv,.gz,text/csv,application/gzip",
    hint: "Request your data export from your StoryGraph account settings; StoryGraph sends the library CSV by email. Read status becomes the status, star ratings, dates and reviews carry over.",
  },
];

export interface ConflictOption {
  id: ConflictPolicy;
  label: string;
  hint: string;
}

export const CONFLICT_OPTIONS: readonly ConflictOption[] = [
  { id: "skip", label: "Skip", hint: "Keep what is already in your library." },
  { id: "overwrite", label: "Overwrite", hint: "Replace your entry with the imported values." },
  {
    id: "merge-newer-progress",
    label: "Merge, keep the furthest progress",
    hint: "Take the imported values only if they are further along; always fill in blanks.",
  },
];

export function sourceOption(id: SourceChoice): SourceOption {
  return SOURCES.find((s) => s.id === id) ?? (SOURCES[0] as SourceOption);
}
