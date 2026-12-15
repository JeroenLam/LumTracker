import type { ModuleId } from "@/modules/registry";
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

/**
 * The cookie is one JSON object. The top-level fields are Watch's settings (the format before
 * modules existed, so an old cookie keeps working); the other modules keep theirs in a nested
 * object under their id (`{"view": "list", "read": {"view": "grid", "sort": "title"}}`).
 */
type Stored = Record<string, unknown>;

function readStored(): Stored {
  try {
    const raw = cookieValue();
    if (!raw) return {};
    const data = JSON.parse(decodeURIComponent(raw)) as unknown;
    return typeof data === "object" && data !== null ? (data as Stored) : {};
  } catch {
    return {};
  }
}

function parsePrefs(data: Stored): LibraryPrefs {
  return {
    view: data.view === "list" ? "list" : "grid",
    group: GROUP_MODES.find((m) => m === data.group) ?? DEFAULT_PREFS.group,
    sort: SORTS.find((s) => s.id === data.sort)?.id ?? DEFAULT_PREFS.sort,
    dir: data.dir === "asc" || data.dir === "desc" ? data.dir : "",
    hideCompleted: data.hideCompleted === true,
    pageSize: toPageSize(data.pageSize),
  };
}

/** The saved settings of a module; anything missing or invalid falls back to its default. */
export function readPrefs(module: ModuleId = "watch"): LibraryPrefs {
  const stored = readStored();
  if (module === "watch") return parsePrefs(stored);
  const own = stored[module];
  return typeof own === "object" && own !== null ? parsePrefs(own as Stored) : DEFAULT_PREFS;
}

/** Save some settings of a module, keeping the others. The cookie lasts a year and is never sent cross-site. */
export function writePrefs(change: Partial<LibraryPrefs>, module: ModuleId = "watch"): LibraryPrefs {
  const stored = readStored();
  const next = { ...readPrefs(module), ...change };
  const data: Stored = module === "watch" ? { ...stored, ...next } : { ...stored, [module]: next };
  try {
    const secure = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${LIBRARY_COOKIE}=${encodeURIComponent(JSON.stringify(data))}; Path=/; Max-Age=${MAX_AGE_SECONDS}; SameSite=Lax${secure}`;
  } catch {
    /* cookies unavailable: the choice holds for this visit only */
  }
  return next;
}

/** Forget every saved library setting. */
export function clearPrefs(): void {
  document.cookie = `${LIBRARY_COOKIE}=; Path=/; Max-Age=0; SameSite=Lax`;
}
