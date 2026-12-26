import { useId, useState } from "react";
import { useIsMobile } from "@/ui/useUiMode";
import { seasonName } from "@/features/media/units";
import { useMarkSeason, type Entry, type SeasonSummary } from "./api";
import { hasSeasons, orderedSeasons } from "./seasons";
import { ProgressMeter } from "./ProgressBar";
import { formatScore } from "./score";

const STATE_LABEL: Record<SeasonSummary["state"], string> = {
  not_started: "Not started",
  watching: "Watching",
  completed: "Completed",
};

const STATE_STYLE: Record<SeasonSummary["state"], string> = {
  not_started:
    "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
  watching: "bg-sky-100 text-sky-800 dark:bg-sky-900/60 dark:text-sky-200",
  completed:
    "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-200",
};

interface RowsProps {
  entry: Pick<Entry, "id" | "seasons"> & {
    media: Pick<Entry["media"], "title">;
  };
  readOnly?: boolean;
  id?: string;
}

/** One row per season: episodes done/total, a progress bar, state, score and a quick mark-watched toggle. */
export function SeasonRows({ entry, readOnly = false, id }: RowsProps) {
  const mark = useMarkSeason(entry.id);
  const mobile = useIsMobile();
  const seasons = orderedSeasons(entry.seasons ?? []);
  if (seasons.length === 0) return null;
  return (
    <ul
      id={id}
      aria-label={`Seasons of ${entry.media.title}`}
      className="space-y-2"
    >
      {seasons.map((s) => {
        const name = seasonName(s.season_number, s.season_name);
        const done = s.state === "completed";
        const busy =
          mark.isPending && mark.variables?.season === s.season_number;
        return (
          <li
            key={s.season_number}
            className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-sm dark:border-slate-800 dark:bg-slate-950/40"
          >
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-medium">{name}</span>
              {s.year !== null && (
                <span className="text-xs text-slate-500">{s.year}</span>
              )}
              <span
                className={`rounded px-1.5 py-0.5 text-xs font-medium ${STATE_STYLE[s.state]}`}
              >
                {STATE_LABEL[s.state]}
              </span>
              {s.score !== null && (
                <span
                  title={`${name} score`}
                  className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-semibold text-amber-800 dark:bg-amber-900/60 dark:text-amber-200"
                >
                  ★ {formatScore(s.score)}
                </span>
              )}
              <span
                className="ml-auto text-xs text-slate-500"
                data-testid={`season-count-${s.season_number}`}
              >
                {s.completed_count} / {s.unit_count} episodes
              </span>
              <button
                type="button"
                disabled={readOnly || busy}
                title={readOnly ? "Unavailable offline" : undefined}
                onClick={() =>
                  mark.mutate({ season: s.season_number, completed: !done })
                }
                aria-label={`Mark ${name} of ${entry.media.title} as ${done ? "unwatched" : "watched"}`}
                className={`rounded-md border border-slate-300 px-2 py-0.5 text-xs font-medium hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800${
                  mobile ? " min-h-11 min-w-16" : ""
                }`}
              >
                {done ? "Unwatch" : "Watched"}
              </button>
            </div>
            <div className="mt-1.5">
              <ProgressMeter
                now={s.completed_count}
                max={s.unit_count}
                label={`Progress for ${name} of ${entry.media.title}`}
              />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

interface ToggleProps {
  expanded: boolean;
  onToggle: () => void;
  title: string;
  controls: string;
}

/** The chevron button that opens/closes a season list (`aria-expanded` + `aria-controls`). */
export function SeasonsToggle({
  expanded,
  onToggle,
  title,
  controls,
}: ToggleProps) {
  const mobile = useIsMobile();
  return (
    <button
      type="button"
      aria-expanded={expanded}
      aria-controls={controls}
      aria-label={`${expanded ? "Hide" : "Show"} seasons of ${title}`}
      onClick={onToggle}
      className={`inline-flex items-center gap-1 rounded-md border border-slate-300 px-2 py-1 text-sm hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800${
        mobile ? " min-h-11 px-3" : ""
      }`}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 20 20"
        className={`h-4 w-4 fill-current transition-transform ${expanded ? "rotate-90" : ""}`}
      >
        <path d="M7 4l6 6-6 6-1.4-1.4L10.2 10 5.6 5.4z" />
      </svg>
      <span>Seasons</span>
    </button>
  );
}

/** Expander + rows in one piece, collapsed by default; renders nothing for entries without seasons. */
export function SeasonsExpander({ entry, readOnly }: Omit<RowsProps, "id">) {
  const [expanded, setExpanded] = useState(false);
  const panel = useId();
  if (!hasSeasons(entry)) return null;
  return (
    <div className="w-full space-y-2">
      <SeasonsToggle
        expanded={expanded}
        onToggle={() => setExpanded((v) => !v)}
        title={entry.media.title}
        controls={panel}
      />
      <div id={panel} hidden={!expanded}>
        {expanded && <SeasonRows entry={entry} readOnly={readOnly} />}
      </div>
    </div>
  );
}
