import { useCallback, useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { Sheet } from "@/components/Sheet";
import { useIsMobile } from "@/ui/useUiMode";
import { mediaTypesOfModule } from "@/modules/registry";
import { useOnline } from "@/pwa/useOnline";
import { entriesOf, useGroupedLibrary } from "@/features/groups/api";
import { GroupedLibrary } from "@/features/groups/GroupedLibrary";
import {
  useLibraryFranchises,
  useLibraryList,
  useLibraryStats,
  useUpdateEntry,
} from "./api";
import type { Entry, EntryPatch } from "./api";
import { EntryItem } from "./EntryItem";
import { prefetchList, usePrefetchNeighbours } from "./prefetch";
import {
  DEFAULT_SORT,
  isDescending,
  PAGE_SIZES,
  parseParams,
  toSearchParams,
  type GroupMode,
  type LibraryParams,
  type PageSize,
  type SavedParams,
} from "./params";
import { SORTS, STATUSES } from "./statuses";
import { useGroupMode } from "./useGroupMode";
import { useHideCompleted } from "./useHideCompleted";
import { usePageSize } from "./usePageSize";
import { useSortPref } from "./useSortPref";
import { listClass, useViewMode, type ViewMode } from "./useViewMode";
import { useCurrentModule, useModulePath } from "@/modules/useCurrentModule";

const field =
  "rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900";

/** Text input that reports changes only after the user pauses typing. */
function DebouncedInput({
  value,
  onCommit,
  label,
  ...rest
}: { value: string; onCommit: (v: string) => void; label: string } & Omit<
  React.InputHTMLAttributes<HTMLInputElement>,
  "value" | "onChange"
>) {
  const [draft, setDraft] = useState(value);
  const [seen, setSeen] = useState(value);
  if (value !== seen) {
    setSeen(value);
    setDraft(value);
  }
  useEffect(() => {
    if (draft === value) return;
    const t = setTimeout(() => onCommit(draft), 250);
    return () => clearTimeout(t);
  }, [draft, value, onCommit]);
  return (
    <input
      {...rest}
      aria-label={label}
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => draft !== value && onCommit(draft)}
      className={field}
    />
  );
}

/** True only after `value` has been true for `ms`, so quick (cached or fast) switches never flash. */
function useDelayed(value: boolean, ms: number): boolean {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!value) return;
    const t = setTimeout(() => setShown(true), ms);
    return () => {
      clearTimeout(t);
      setShown(false);
    };
  }, [value, ms]);
  return value && shown;
}

/** "Per page" choice: how many entries one library page holds. */
function PageSizeSelect({
  value,
  onChange,
}: {
  value: PageSize;
  onChange: (n: PageSize) => void;
}) {
  return (
    <select
      aria-label="Per page"
      value={value}
      onChange={(e) => onChange(Number(e.target.value) as PageSize)}
      className={field}
    >
      {PAGE_SIZES.map((n) => (
        <option key={n} value={n}>
          {n} per page
        </option>
      ))}
    </select>
  );
}

function ViewToggle({
  view,
  onChange,
}: {
  view: ViewMode;
  onChange: (v: ViewMode) => void;
}) {
  return (
    <div
      role="group"
      aria-label="View"
      className="inline-flex overflow-hidden rounded-md border border-slate-300 dark:border-slate-700"
    >
      {(["grid", "list"] as const).map((v) => (
        <button
          key={v}
          type="button"
          aria-pressed={view === v}
          onClick={() => onChange(v)}
          className={`px-3 py-1.5 text-sm capitalize ${
            view === v
              ? "bg-brand-600 text-white"
              : "bg-white hover:bg-slate-100 dark:bg-slate-900 dark:hover:bg-slate-800"
          }`}
        >
          {v}
        </button>
      ))}
    </div>
  );
}

export function LibraryView() {
  const mp = useModulePath();
  const [sp, setSp] = useSearchParams();
  const [savedMode, saveMode] = useGroupMode();
  const [savedSort, saveSort] = useSortPref();
  const [savedHide, saveHide] = useHideCompleted();
  const [savedSize, saveSize] = usePageSize();
  const saved: SavedParams = {
    mode: savedMode,
    ...savedSort,
    hideCompleted: savedHide,
    pageSize: savedSize,
  };
  const module = useCurrentModule();
  const params = parseParams(sp, saved, module.id);
  const [savedView, setView] = useViewMode();
  const mobile = useIsMobile();
  // The mobile layout is always a single-column list.
  const view: ViewMode = mobile ? "list" : savedView;
  const [filtersOpen, setFiltersOpen] = useState(false);
  const touch = mobile ? " [&_button]:min-h-11" : "";
  const flat = useLibraryList(params);
  const grouped = useLibraryFranchises(params);
  // Both hooks share the page/filter state; only the active one is fetched.
  const customGroups = useGroupedLibrary(params);
  const list = params.groups ? customGroups : params.group ? grouped : flat;
  const stats = useLibraryStats(module.id, params.type, params.status);
  const update = useUpdateEntry();
  const online = useOnline();
  const client = useQueryClient();
  const { mutate } = update;
  // Stable, so memoized cards do not re-render when only the tab changes.
  const onUpdate = useCallback(
    (id: number, patch: EntryPatch) => mutate({ id, patch }),
    [mutate],
  );

  // A cold switch keeps showing the previous page (keepPreviousData); `placeholder` marks it.
  const placeholder = list.isPlaceholderData;
  const showBusy = useDelayed(placeholder, 120);
  usePrefetchNeighbours(
    params,
    list.isSuccess && !placeholder,
    list.data?.total,
    stats.data,
    online,
  );

  // The clicked tab/chip is highlighted at once, before the URL (and the data) catch up.
  const spKey = sp.toString();
  const [picked, setPicked] = useState<{
    at: string;
    status?: string;
    type?: string;
  } | null>(null);
  if (picked && picked.at !== spKey) setPicked(null);
  const activeStatus = picked?.status ?? params.status;
  const activeType = picked?.type ?? params.type;
  /** Warm the cache as soon as the pointer, focus or a finger is on a tab or chip. */
  const warm = (change: Partial<LibraryParams>) => {
    const go = () => prefetchList(client, { ...params, ...change });
    return {
      onPointerEnter: go,
      onPointerDown: go,
      onFocus: go,
      onTouchStart: go,
    };
  };

  /** Change filters; anything but the page itself sends you back to page 1. */
  const patch = (change: Partial<LibraryParams>, replace = false) => {
    const next = { ...params, page: 1, ...change };
    let now = saved;
    if ("sort" in change || "dir" in change) {
      // Sort order and direction are remembered across visits, like the grouping and view.
      now = { ...saved, sort: next.sort, dir: next.dir };
      saveSort({ sort: next.sort, dir: next.dir });
    }
    if ("hideCompleted" in change) {
      now = { ...now, hideCompleted: next.hideCompleted };
      saveHide(next.hideCompleted);
    }
    if ("pageSize" in change) {
      now = { ...now, pageSize: next.pageSize };
      saveSize(next.pageSize);
    }
    setSp(toSearchParams(next, now), { replace });
  };

  /** Choose the grouping, remember it for later visits and drop `group=` from the URL. */
  const chooseMode = (mode: GroupMode) => {
    saveMode(mode);
    setSp(
      toSearchParams(
        {
          ...params,
          page: 1,
          mode,
          group: mode === "franchise",
          groups: mode === "custom",
        },
        { ...saved, mode },
      ),
    );
  };

  const counts = stats.data?.by_status ?? {};
  const tabs = [
    { id: "" as const, label: "All", count: stats.data?.total },
    ...STATUSES.map((s) => ({ id: s.id, label: s.label, count: counts[s.id] })),
  ];

  const byType = stats.data?.by_type ?? {};
  const typeChips = [
    {
      id: "",
      label: "All",
      count: stats.data
        ? Object.values(byType).reduce((a, b) => a + b, 0)
        : undefined,
    },
    ...mediaTypesOfModule(module.id).map((t) => ({
      id: t.id,
      label: t.label,
      count: stats.data ? (byType[t.id] ?? 0) : undefined,
    })),
  ];

  const total = list.data?.total ?? 0;
  const hasGroupCards = (customGroups.data?.items ?? []).some(
    (i) => i.kind === "group",
  );
  const unit =
    params.groups && hasGroupCards
      ? "item"
      : params.group
        ? "franchise"
        : "entry";
  const pages = Math.max(1, Math.ceil(total / params.pageSize));
  const from = (params.page - 1) * params.pageSize + 1;
  const to = Math.min(total, params.page * params.pageSize);
  // A page past the end (a stale link, or entries removed meanwhile) is never shown empty:
  // go to the last page instead.
  const lastPage = pages;
  const pastEnd =
    list.isSuccess && !placeholder && total > 0 && params.page > lastPage;
  useEffect(() => {
    if (pastEnd)
      setSp(toSearchParams({ ...params, page: lastPage }, saved), {
        replace: true,
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pastEnd, lastPage]);
  const filtered = Boolean(
    params.q || params.genre || params.type || params.status,
  );
  const shown: Entry[] = params.groups
    ? entriesOf(customGroups.data?.items ?? [])
    : params.group
      ? (grouped.data?.items ?? []).flatMap((g) => g.entries)
      : (flat.data?.items ?? []);
  const activeFilters = [
    params.genre,
    params.hideCompleted,
    params.group,
    params.sort !== DEFAULT_SORT || params.dir !== "",
  ].filter(Boolean).length;
  const genres = [...new Set(shown.flatMap((e) => e.media.genres))].sort();

  return (
    <div className="mt-4 space-y-4">
      <div
        role="tablist"
        aria-label="Status"
        className={`-mx-4 flex gap-1 overflow-x-auto px-4 pb-1${touch}`}
      >
        {tabs.map((t) => {
          const active = activeStatus === t.id;
          return (
            <button
              key={t.id || "all"}
              type="button"
              role="tab"
              aria-selected={active}
              {...warm({ status: t.id })}
              onClick={() => {
                setPicked({ at: spKey, status: t.id });
                patch({ status: t.id });
              }}
              className={`shrink-0 rounded-md px-3 py-1.5 text-sm font-medium ${
                active
                  ? "bg-brand-600 text-white"
                  : "text-slate-600 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {t.label}
              {t.count !== undefined && (
                <span className="ml-1.5 opacity-75">{t.count}</span>
              )}
            </button>
          );
        })}
      </div>

      <div
        role="group"
        aria-label="Media type"
        className={`-mx-4 flex gap-1.5 overflow-x-auto px-4 pb-1${touch}`}
      >
        {typeChips.map((t) => {
          const active = activeType === t.id;
          return (
            <button
              key={t.id || "all"}
              type="button"
              aria-pressed={active}
              {...warm({ type: t.id })}
              onClick={() => {
                setPicked({ at: spKey, type: t.id });
                patch({ type: t.id });
              }}
              className={`shrink-0 rounded-full border px-3 py-1 text-sm ${
                active
                  ? "border-brand-600 bg-brand-600 text-white"
                  : "border-slate-300 text-slate-600 hover:bg-slate-200 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {t.label}
              {t.count !== undefined && (
                <span className="ml-1.5 opacity-75">{t.count}</span>
              )}
            </button>
          );
        })}
      </div>

      {mobile ? (
        <div className="flex items-center gap-2">
          <div className="min-w-0 flex-1 [&_input]:min-h-11 [&_input]:w-full">
            <DebouncedInput
              type="search"
              label="Search library"
              placeholder="Filter by title"
              value={params.q}
              onCommit={(q) => patch({ q }, true)}
            />
          </div>
          <button
            type="button"
            onClick={() => setFiltersOpen(true)}
            aria-haspopup="dialog"
            className={`${field} min-h-11 shrink-0 px-4 font-medium`}
          >
            Filter and sort
            {activeFilters > 0 && (
              <span className="ml-1.5 rounded-full bg-brand-600 px-1.5 text-xs text-white">
                {activeFilters}
              </span>
            )}
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <DebouncedInput
            type="search"
            label="Search library"
            placeholder="Filter by title"
            value={params.q}
            onCommit={(q) => patch({ q }, true)}
          />
          <DebouncedInput
            label="Genre"
            placeholder="Genre"
            list="library-genres"
            value={params.genre}
            onCommit={(genre) => patch({ genre }, true)}
          />
          <datalist id="library-genres">
            {genres.map((g) => (
              <option key={g} value={g} />
            ))}
          </datalist>
          <select
            aria-label="Sort by"
            value={params.sort}
            onChange={(e) =>
              patch({ sort: e.target.value as LibraryParams["sort"], dir: "" })
            }
            className={field}
          >
            {SORTS.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() =>
              patch({ dir: isDescending(params) ? "asc" : "desc" })
            }
            aria-label={
              isDescending(params)
                ? "Descending, switch to ascending"
                : "Ascending, switch to descending"
            }
            className={field}
          >
            {isDescending(params) ? "↓" : "↑"}
            {mobile && (isDescending(params) ? " Descending" : " Ascending")}
          </button>
          <button
            type="button"
            aria-pressed={params.group}
            onClick={() => chooseMode(params.group ? "none" : "franchise")}
            className={`${field} ${params.group ? "!bg-brand-600 !text-white" : ""}`}
          >
            Group by franchise
          </button>
          <button
            type="button"
            aria-pressed={params.groups}
            onClick={() => chooseMode(params.groups ? "none" : "custom")}
            className={`${field} ${params.groups ? "!bg-brand-600 !text-white" : ""}`}
          >
            My groups
          </button>
          <button
            type="button"
            aria-pressed={params.hideCompleted}
            title={
              params.status === "completed"
                ? "Not applied while the Completed tab is selected"
                : "Leave completed entries out of the library"
            }
            onClick={() => patch({ hideCompleted: !params.hideCompleted })}
            className={`${field} ${params.hideCompleted ? "!bg-brand-600 !text-white" : ""}`}
          >
            Hide completed
          </button>
          <PageSizeSelect
            value={params.pageSize}
            onChange={(pageSize) => patch({ pageSize })}
          />
          <div className="ml-auto">
            <ViewToggle view={view} onChange={setView} />
          </div>
        </div>
      )}

      {mobile && filtersOpen && (
        <Sheet title="Filter and sort" onClose={() => setFiltersOpen(false)}>
          <div className="flex flex-col gap-3 [&_button]:min-h-11 [&_input]:min-h-11 [&_select]:min-h-11 [&_input]:w-full">
            <DebouncedInput
              label="Genre"
              placeholder="Genre"
              list="library-genres"
              value={params.genre}
              onCommit={(genre) => patch({ genre }, true)}
            />
            <datalist id="library-genres">
              {genres.map((g) => (
                <option key={g} value={g} />
              ))}
            </datalist>
            <select
              aria-label="Sort by"
              value={params.sort}
              onChange={(e) =>
                patch({
                  sort: e.target.value as LibraryParams["sort"],
                  dir: "",
                })
              }
              className={field}
            >
              {SORTS.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() =>
                patch({ dir: isDescending(params) ? "asc" : "desc" })
              }
              aria-label={
                isDescending(params)
                  ? "Descending, switch to ascending"
                  : "Ascending, switch to descending"
              }
              className={field}
            >
              {isDescending(params) ? "↓" : "↑"}
              {mobile && (isDescending(params) ? " Descending" : " Ascending")}
            </button>
            <button
              type="button"
              aria-pressed={params.group}
              onClick={() => chooseMode(params.group ? "none" : "franchise")}
              className={`${field} ${params.group ? "!bg-brand-600 !text-white" : ""}`}
            >
              Group by franchise
            </button>
            <button
              type="button"
              aria-pressed={params.groups}
              onClick={() => chooseMode(params.groups ? "none" : "custom")}
              className={`${field} ${params.groups ? "!bg-brand-600 !text-white" : ""}`}
            >
              My groups
            </button>
            <button
              type="button"
              aria-pressed={params.hideCompleted}
              title={
                params.status === "completed"
                  ? "Not applied while the Completed tab is selected"
                  : "Leave completed entries out of the library"
              }
              onClick={() => patch({ hideCompleted: !params.hideCompleted })}
              className={`${field} ${params.hideCompleted ? "!bg-brand-600 !text-white" : ""}`}
            >
              Hide completed
            </button>
            <PageSizeSelect
              value={params.pageSize}
              onChange={(pageSize) => patch({ pageSize })}
            />
          </div>
        </Sheet>
      )}

      {update.isError && <ErrorMessage error={update.error} />}

      {showBusy && (
        <div
          aria-hidden="true"
          data-testid="library-progress"
          className="lt-progress fixed inset-x-0 top-0 z-50 h-0.5 overflow-hidden bg-brand-600/20"
        />
      )}
      <p aria-live="polite" className="sr-only">
        {placeholder ? "Loading library" : ""}
      </p>
      <div
        aria-busy={placeholder}
        className={`transition-opacity duration-150 ${showBusy ? "opacity-60" : ""}`}
      >
        {list.isPending ? (
          <Spinner label="Loading library" />
        ) : list.isError ? (
          <div className="space-y-2">
            <ErrorMessage error={list.error} />
            <button
              type="button"
              onClick={() => void list.refetch()}
              className={field}
            >
              Retry
            </button>
          </div>
        ) : list.data.items.length === 0 ? (
          filtered ? (
            <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
              <p>No entries match these filters.</p>
              <button
                type="button"
                onClick={() => setSp(new URLSearchParams())}
                className="mt-2 text-brand-600 underline dark:text-brand-500"
              >
                Clear filters
              </button>
            </div>
          ) : (
            <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
              <p>Your library is empty.</p>
              <Link
                to={mp("/search")}
                className="mt-2 inline-block text-brand-600 underline dark:text-brand-500"
              >
                Search for something to add
              </Link>
            </div>
          )
        ) : (
          <>
            {params.groups ? (
              <GroupedLibrary
                items={customGroups.data?.items ?? []}
                view={view}
                readOnly={!online}
                onUpdate={onUpdate}
              />
            ) : params.group ? (
              <div className="space-y-6">
                {grouped.data?.items.map((g) => (
                  <section
                    key={g.key}
                    aria-label={`Franchise ${g.title}`}
                    className="space-y-2"
                  >
                    <h2 className="text-lg font-semibold">
                      {g.title}
                      <span className="ml-2 text-sm font-normal text-slate-500">
                        {g.entries.length} of {g.size} in your library
                      </span>
                    </h2>
                    <ul className={listClass(view)}>
                      {g.entries.map((entry) => (
                        <EntryItem
                          key={entry.id}
                          entry={entry}
                          view={view}
                          readOnly={!online}
                          onUpdate={onUpdate}
                        />
                      ))}
                    </ul>
                  </section>
                ))}
              </div>
            ) : (
              <ul aria-label="Library entries" className={listClass(view)}>
                {flat.data?.items.map((entry) => (
                  <EntryItem
                    key={entry.id}
                    entry={entry}
                    view={view}
                    readOnly={!online}
                    onUpdate={onUpdate}
                  />
                ))}
              </ul>
            )}
            <nav
              aria-label="Pagination"
              className={`flex items-center justify-between gap-2 text-sm${touch}`}
            >
              <button
                type="button"
                disabled={params.page <= 1}
                onClick={() =>
                  setSp(
                    toSearchParams({ ...params, page: params.page - 1 }, saved),
                  )
                }
                className={`${field} disabled:opacity-40`}
              >
                Previous
              </button>
              <span>
                Page {params.page} of {pages} · {from}–{to} of {total}{" "}
                {total === 1 ? unit : unit === "entry" ? "entries" : `${unit}s`}
              </span>
              <button
                type="button"
                disabled={params.page >= pages}
                onClick={() =>
                  setSp(
                    toSearchParams({ ...params, page: params.page + 1 }, saved),
                  )
                }
                className={`${field} disabled:opacity-40`}
              >
                Next
              </button>
            </nav>
          </>
        )}
      </div>
    </div>
  );
}
