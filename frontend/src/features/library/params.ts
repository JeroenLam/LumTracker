import { MEDIA_TYPES } from "@/config/mediaTypes";
import { SORTS, STATUSES, type LibraryStatus, type SortKey } from "./statuses";

export const PAGE_SIZE = 24;
export const DEFAULT_SORT: SortKey = "updated";

/** How the library groups entries: the user's own groups, franchises, or not at all. */
export type GroupMode = "custom" | "franchise" | "none";
export const GROUP_MODES: readonly GroupMode[] = ["custom", "franchise", "none"];
/** Own groups are the default view; `group=none` in the URL (or the saved choice) turns them off. */
export const DEFAULT_GROUP_MODE: GroupMode = "custom";

/** Library filter state; it lives in the URL query string so views can be bookmarked. */
export interface LibraryParams {
  status: LibraryStatus | "";
  type: string;
  q: string;
  genre: string;
  sort: SortKey;
  /** Explicit direction; empty means the backend default for the sort key. */
  dir: "asc" | "desc" | "";
  /** Resolved grouping: the URL's `group=` value, else the saved preference. */
  mode: GroupMode;
  /** Group entries by franchise (`group=franchise` in the URL). */
  group: boolean;
  /** Show the user's own groups as collapsed cards (`group=custom`; excludes `group`). */
  groups: boolean;
  /** 1-based. */
  page: number;
}

/** `fallback` is the saved preference, used when the URL has no (valid) `group` value. */
export function parseParams(sp: URLSearchParams, fallback: GroupMode = DEFAULT_GROUP_MODE): LibraryParams {
  const raw = sp.get("group");
  const mode = GROUP_MODES.find((m) => m === raw) ?? fallback;
  const status = sp.get("status") ?? "";
  const type = sp.get("type") ?? "";
  const sort = sp.get("sort") ?? "";
  const dir = sp.get("dir");
  const page = Number.parseInt(sp.get("page") ?? "1", 10);
  return {
    status: STATUSES.some((s) => s.id === status) ? (status as LibraryStatus) : "",
    type: MEDIA_TYPES.some((t) => t.id === type) ? type : "",
    q: sp.get("q") ?? "",
    genre: sp.get("genre") ?? "",
    sort: SORTS.some((s) => s.id === sort) ? (sort as SortKey) : DEFAULT_SORT,
    dir: dir === "asc" || dir === "desc" ? dir : "",
    mode,
    group: mode === "franchise",
    groups: mode === "custom",
    page: Number.isFinite(page) && page > 0 ? page : 1,
  };
}

/** Serialize, leaving defaults (and a grouping equal to the saved preference) out so the URL stays short. */
export function toSearchParams(p: LibraryParams, fallback: GroupMode = DEFAULT_GROUP_MODE): URLSearchParams {
  const sp = new URLSearchParams();
  if (p.status) sp.set("status", p.status);
  if (p.type) sp.set("type", p.type);
  if (p.q) sp.set("q", p.q);
  if (p.genre) sp.set("genre", p.genre);
  if (p.sort !== DEFAULT_SORT) sp.set("sort", p.sort);
  if (p.dir) sp.set("dir", p.dir);
  const mode: GroupMode = p.groups ? "custom" : p.group ? "franchise" : "none";
  if (mode !== fallback) sp.set("group", mode);
  if (p.page > 1) sp.set("page", String(p.page));
  return sp;
}

/** Backend default: ascending for titles, descending for everything else. */
export function isDescending(p: Pick<LibraryParams, "sort" | "dir">): boolean {
  return p.dir ? p.dir === "desc" : p.sort !== "title";
}
