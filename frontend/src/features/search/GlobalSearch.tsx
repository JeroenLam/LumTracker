import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { Link } from "react-router-dom";
import { useModules } from "@/modules/useModules";
import { useDebouncedValue } from "./useDebouncedValue";
import { GLOBAL_SEARCH_MIN, useGlobalSearch } from "./globalSearch";

const DEBOUNCE_MS = 250;
const PANEL_ID = "global-search-results";
const HIT = "a[data-global-hit]";

/** Typing in these never starts the "/" shortcut. */
function isEditable(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  return el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
}

/**
 * The hits of the query, grouped by module. Mounted only while the list is open, so an idle search
 * box makes no requests.
 */
function GlobalResults({ q, onPick }: { q: string; onPick: () => void }) {
  const { enabledModules } = useModules();
  const groups = useGlobalSearch(q, enabledModules);
  const active = q.length >= GLOBAL_SEARCH_MIN;
  const settled = active && groups.every((g) => !g.pending);
  const total = groups.reduce((n, g) => n + g.hits.length, 0);
  return (
    <>
      {!active ? (
        <p className="px-2 py-1 text-sm text-slate-500">Type at least {GLOBAL_SEARCH_MIN} characters.</p>
      ) : (
        <>
          <p role="status" className="px-2 pb-1 text-xs text-slate-500">
            {settled ? (total === 0 ? "No results" : `${total} ${total === 1 ? "result" : "results"}`) : "Searching"}
          </p>
          {groups.map((g) => (
            <section key={g.module.id} aria-labelledby={`global-search-${g.module.id}`} className="pb-1">
              <h3 id={`global-search-${g.module.id}`} className="px-2 pt-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                {g.module.label}
              </h3>
              {g.pending ? (
                <p className="px-2 py-1 text-sm text-slate-500">Searching {g.module.label}</p>
              ) : g.error ? (
                <p role="alert" className="px-2 py-1 text-sm text-red-700 dark:text-red-300">
                  Could not search {g.module.label}
                </p>
              ) : g.hits.length === 0 ? (
                <p className="px-2 py-1 text-sm text-slate-500">No matches in {g.module.label}</p>
              ) : (
                <ul className="space-y-0.5">
                  {g.hits.map((h) => (
                    <li key={h.key}>
                      <Link
                        to={h.to}
                        data-global-hit
                        onClick={onPick}
                        className="flex min-h-11 flex-col rounded px-2 py-1 text-sm hover:bg-slate-100 focus-visible:bg-slate-100 focus-visible:outline-none dark:hover:bg-slate-800 dark:focus-visible:bg-slate-800"
                      >
                        <span className="truncate font-medium">{h.title}</span>
                        {h.detail && <span className="truncate text-xs text-slate-500">{h.detail}</span>}
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ))}
        </>
      )}
    </>
  );
}

/**
 * The search box of the shell (header on desktop, top bar on mobile). It searches every enabled
 * module at once and lists the hits grouped by module. Keyboard: "/" focuses it from anywhere,
 * Enter opens the first hit, ArrowDown moves into the results, ArrowUp/Down move between them,
 * Escape closes the list (a second Escape leaves the box).
 */
export function GlobalSearch({ variant }: { variant: "header" | "topbar" }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const q = useDebouncedValue(text.trim(), DEBOUNCE_MS);

  // "/" focuses the box from anywhere that is not a text field.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || isEditable(e.target)) return;
      e.preventDefault();
      inputRef.current?.focus();
      setOpen(true);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const hits = () => Array.from(panelRef.current?.querySelectorAll<HTMLAnchorElement>(HIT) ?? []);
  const leave = () => {
    setOpen(false);
    inputRef.current?.focus();
  };

  const onInputKey = (e: ReactKeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      hits()[0]?.focus();
    } else if (e.key === "Enter") {
      // The first hit's link opens its page (and closes the list through its click).
      e.preventDefault();
      if (open) panelRef.current?.querySelector<HTMLAnchorElement>(HIT)?.click();
    } else if (e.key === "Escape") {
      if (open) setOpen(false);
      else {
        setText("");
        inputRef.current?.blur();
      }
    }
  };

  const onPanelKey = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const links = hits();
    const index = links.indexOf(document.activeElement as HTMLAnchorElement);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (e.key === "ArrowUp" && index <= 0) return leave();
      const next = e.key === "ArrowDown" ? Math.min(index + 1, links.length - 1) : index - 1;
      links[next]?.focus();
    } else if (e.key === "Escape") {
      e.preventDefault();
      leave();
    }
  };

  const showPanel = open && text.trim().length > 0;
  const width = variant === "header" ? "w-full max-w-sm" : "min-w-0 flex-1";
  const dropdown = variant === "header" ? "right-0 w-[min(26rem,calc(100vw-2rem))]" : "left-0 right-0";

  return (
    <div
      role="search"
      className={`relative ${width}`}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOpen(false);
      }}
    >
      <label htmlFor="global-search-input" className="sr-only">
        Search all modules
      </label>
      <input
        id="global-search-input"
        ref={inputRef}
        type="search"
        value={text}
        maxLength={200}
        placeholder="Search everything"
        autoComplete="off"
        aria-expanded={showPanel}
        aria-controls={PANEL_ID}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onKeyDown={onInputKey}
        className="w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
      />
      {showPanel && (
        <div
          id={PANEL_ID}
          ref={panelRef}
          role="region"
          aria-label="Search results"
          onKeyDown={onPanelKey}
          className={`absolute top-full z-50 mt-1 max-h-[70dvh] overflow-y-auto rounded-md border border-slate-200 bg-white p-2 shadow-lg dark:border-slate-700 dark:bg-slate-900 ${dropdown}`}
        >
          <GlobalResults q={q} onPick={() => setOpen(false)} />
        </div>
      )}
    </div>
  );
}
