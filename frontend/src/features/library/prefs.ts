import {
  DEFAULT_GROUP_MODE,
  DEFAULT_SORT,
  DEFAULT_PAGE_SIZE,
  GROUP_MODES,
  toPageSize,
  type GroupMode,
  type PageSize,
} from "./params";
import { SORTS, type SortKey } from "./statuses";

/** Name of the cookie that remembers the library display settings. */
export const LIBRARY_COOKIE = "lumtracker_library";
const MAX_AGE_SECONDS = 365 * 24 * 60 * 60;

export type ViewMode = "grid" | "list";
export type SortDir = "" | "asc" | "desc";

/** The library settings kept across visits (everything else lives in the URL). */
export interface LibraryPrefs {
  view: ViewMode;
  /** Own groups, franchises or no grouping. */
  group: GroupMode;
  sort: SortKey;
  /** Explicit direction; empty means the default for the sort key. */
  dir: SortDir;
  /** Leave completed entries out of the library listings. */
  hideCompleted: boolean;
  /** Entries per page (24, 48, 100 or 200). */
  pageSize: PageSize;
}

export const DEFAULT_PREFS: LibraryPrefs = {
  view: "grid",
  group: DEFAULT_GROUP_MODE,
  sort: DEFAULT_SORT,
  dir: "",
  hideCompleted: false,
  pageSize: DEFAULT_PAGE_SIZE,
};

function cookieValue(): string | null {
  for (const part of document.cookie.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === LIBRARY_COOKIE) return rest.join("=");
  }
  return null;
}

/** The saved settings; anything missing or invalid falls back to its default. */
export function readPrefs(): LibraryPrefs {
  try {
    const raw = cookieValue();
    if (!raw) return DEFAULT_PREFS;
    const data = JSON.parse(decodeURIComponent(raw)) as Partial<
      Record<keyof LibraryPrefs, unknown>
    >;
    return {
      view: data.view === "list" ? "list" : "grid",
      group: GROUP_MODES.find((m) => m === data.group) ?? DEFAULT_PREFS.group,
      sort: SORTS.find((s) => s.id === data.sort)?.id ?? DEFAULT_PREFS.sort,
      dir: data.dir === "asc" || data.dir === "desc" ? data.dir : "",
      hideCompleted: data.hideCompleted === true,
      pageSize: toPageSize(data.pageSize),
    };
  } catch {
    return DEFAULT_PREFS;
  }
}

/** Save some settings, keeping the others. The cookie lasts a year and is never sent cross-site. */
export function writePrefs(change: Partial<LibraryPrefs>): LibraryPrefs {
  const next = { ...readPrefs(), ...change };
  try {
    const secure = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${LIBRARY_COOKIE}=${encodeURIComponent(JSON.stringify(next))}; Path=/; Max-Age=${MAX_AGE_SECONDS}; SameSite=Lax${secure}`;
  } catch {
    /* cookies unavailable: the choice holds for this visit only */
  }
  return next;
}

/** Forget every saved library setting. */
export function clearPrefs(): void {
  document.cookie = `${LIBRARY_COOKIE}=; Path=/; Max-Age=0; SameSite=Lax`;
}
