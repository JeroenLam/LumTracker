import { MEDIA_TYPES } from "@/config/mediaTypes";
import { SORTS, STATUSES, type LibraryStatus, type SortKey } from "./statuses";

export const PAGE_SIZE = 24;
export const DEFAULT_SORT: SortKey = "updated";

/** Library filter state; it lives in the URL query string so views can be bookmarked. */
export interface LibraryParams {
  status: LibraryStatus | "";
  type: string;
  q: string;
  genre: string;
  sort: SortKey;
  /** Explicit direction; empty means the backend default for the sort key. */
  dir: "asc" | "desc" | "";
  /** Group entries by franchise (`group=franchise` in the URL). */
  group: boolean;
  /** Show the user's own groups as collapsed cards (`group=custom`; excludes `group`). */
  groups: boolean;
  /** 1-based. */
  page: number;
}

export function parseParams(sp: URLSearchParams): LibraryParams {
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
    group: sp.get("group") === "franchise",
    groups: sp.get("group") === "custom",
    page: Number.isFinite(page) && page > 0 ? page : 1,
  };
}

/** Serialize, leaving defaults out so the URL stays short. */
export function toSearchParams(p: LibraryParams): URLSearchParams {
  const sp = new URLSearchParams();
  if (p.status) sp.set("status", p.status);
  if (p.type) sp.set("type", p.type);
  if (p.q) sp.set("q", p.q);
  if (p.genre) sp.set("genre", p.genre);
  if (p.sort !== DEFAULT_SORT) sp.set("sort", p.sort);
  if (p.dir) sp.set("dir", p.dir);
  if (p.groups) sp.set("group", "custom");
  else if (p.group) sp.set("group", "franchise");
  if (p.page > 1) sp.set("page", String(p.page));
  return sp;
}

/** Backend default: ascending for titles, descending for everything else. */
export function isDescending(p: Pick<LibraryParams, "sort" | "dir">): boolean {
  return p.dir ? p.dir === "desc" : p.sort !== "title";
}
