import { mediaTypesOfModule, type ModuleId } from "@/modules/registry";
import { SORTS, STATUSES, type LibraryStatus, type SortKey } from "./statuses";

/** Entries per page the user can choose; the backend allows up to 200 per request. */
export const PAGE_SIZES = [24, 48, 100, 200] as const;
export type PageSize = (typeof PAGE_SIZES)[number];
export const DEFAULT_PAGE_SIZE: PageSize = 24;

/** `value` if it is one of the offered page sizes, else the default (24). */
export function toPageSize(value: unknown): PageSize {
  return PAGE_SIZES.find((s) => s === value) ?? DEFAULT_PAGE_SIZE;
}
export const DEFAULT_SORT: SortKey = "updated";

/** How the library groups entries: the user's own groups, franchises, or not at all. */
export type GroupMode = "custom" | "franchise" | "none";
export const GROUP_MODES: readonly GroupMode[] = [
  "custom",
  "franchise",
  "none",
];
/** Own groups are the default view; `group=none` in the URL (or the saved choice) turns them off. */
export const DEFAULT_GROUP_MODE: GroupMode = "custom";

/** Library filter state; it lives in the URL query string so views can be bookmarked. */
export interface LibraryParams {
  /** The module whose entries are listed (always sent to the API as `module`). */
  module: ModuleId;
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
  /** Leave completed entries out (`hide=completed|none` in the URL, else the saved choice). */
  hideCompleted: boolean;
  /** Entries (or groups) per page (`limit=` in the URL, else the saved choice). */
  pageSize: PageSize;
  /** 1-based. */
  page: number;
}

/** Settings remembered across visits (the library cookie); the URL overrides them for one view. */
export interface SavedParams {
  mode: GroupMode;
  sort: SortKey;
  dir: "asc" | "desc" | "";
  hideCompleted: boolean;
  pageSize: PageSize;
}

export const DEFAULT_SAVED: SavedParams = {
  mode: DEFAULT_GROUP_MODE,
  sort: DEFAULT_SORT,
  dir: "",
  hideCompleted: false,
  pageSize: DEFAULT_PAGE_SIZE,
};

/** `saved` supplies grouping, sort and direction when the URL has no (valid) value for them. */
export function parseParams(
  sp: URLSearchParams,
  saved: SavedParams = DEFAULT_SAVED,
  module: ModuleId = "watch",
): LibraryParams {
  const raw = sp.get("group");
  const mode = GROUP_MODES.find((m) => m === raw) ?? saved.mode;
  const status = sp.get("status") ?? "";
  const type = sp.get("type") ?? "";
  const sort = sp.get("sort") ?? "";
  const dir = sp.get("dir");
  const hide = sp.get("hide");
  const urlSort = SORTS.some((o) => o.id === sort) ? (sort as SortKey) : null;
  const limit = sp.get("limit");
  const page = Number.parseInt(sp.get("page") ?? "1", 10);
  return {
    module,
    status: STATUSES.some((s) => s.id === status)
      ? (status as LibraryStatus)
      : "",
    // Only the module's own types: `?type=manga` under /watch is ignored.
    type: mediaTypesOfModule(module).some((t) => t.id === type) ? type : "",
    q: sp.get("q") ?? "",
    genre: sp.get("genre") ?? "",
    sort: urlSort ?? saved.sort,
    // A direction in the URL wins; otherwise the saved one, but only for the saved sort key.
    dir:
      dir === "asc" || dir === "desc"
        ? dir
        : urlSort === null || urlSort === saved.sort
          ? saved.dir
          : "",
    mode,
    group: mode === "franchise",
    groups: mode === "custom",
    hideCompleted:
      hide === "completed"
        ? true
        : hide === "none"
          ? false
          : saved.hideCompleted,
    pageSize: PAGE_SIZES.find((s) => String(s) === limit) ?? saved.pageSize,
    page: Number.isFinite(page) && page > 0 ? page : 1,
  };
}

/** Serialize, leaving values equal to the saved settings out so the URL stays short. */
export function toSearchParams(
  p: LibraryParams,
  saved: SavedParams = DEFAULT_SAVED,
): URLSearchParams {
  const sp = new URLSearchParams();
  if (p.status) sp.set("status", p.status);
  if (p.type) sp.set("type", p.type);
  if (p.q) sp.set("q", p.q);
  if (p.genre) sp.set("genre", p.genre);
  if (p.sort !== saved.sort) sp.set("sort", p.sort);
  if (p.dir && (p.sort !== saved.sort || p.dir !== saved.dir))
    sp.set("dir", p.dir);
  const mode: GroupMode = p.groups ? "custom" : p.group ? "franchise" : "none";
  if (mode !== saved.mode) sp.set("group", mode);
  if (p.hideCompleted !== saved.hideCompleted)
    sp.set("hide", p.hideCompleted ? "completed" : "none");
  if (p.pageSize !== saved.pageSize) sp.set("limit", String(p.pageSize));
  if (p.page > 1) sp.set("page", String(p.page));
  return sp;
}

/** Backend default: ascending for titles, descending for everything else. */
export function isDescending(p: Pick<LibraryParams, "sort" | "dir">): boolean {
  return p.dir ? p.dir === "desc" : p.sort !== "title";
}
