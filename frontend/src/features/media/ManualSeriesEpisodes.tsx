import { useState, type ChangeEvent, type FormEvent, type ReactNode } from "react";
import { errorMessage } from "@/api/client";
import { Section } from "@/components/Section";
import { useUpdateManualSeries, type MediaDetail } from "./api";
import {
  MAX_SEASON_NAME,
  SERIES_STATUSES,
  episodeFields,
  episodePatch,
  episodesOut,
  type EpisodeErrors,
  type EpisodeFields,
} from "./manualSeries";
import { seasonName, storedSeasonName } from "./units";

const input =
  "min-h-11 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-base dark:border-slate-700 dark:bg-slate-900";
const primary =
  "inline-flex min-h-11 items-center justify-center rounded-md bg-brand-600 px-4 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500";
const hint = "text-sm text-slate-600 dark:text-slate-400";

/**
 * The episodes panel of a hand-made anime or series: the announced total, the status and the
 * episodes out in each season, plus a new season. Only the changed values are sent
 * (`PATCH /api/media/{id}/manual-series`). Counts only go up; a lower count gets the server's 422 message.
 */
export function ManualSeriesEpisodes({ media }: { media: MediaDetail }) {
  const out = episodesOut(media.units);
  const seasons = [...out.keys()].sort((a, b) => a - b);
  const [f, setF] = useState<EpisodeFields>(() => episodeFields(media, out));
  const [errors, setErrors] = useState<EpisodeErrors>({});
  const [notice, setNotice] = useState<string | null>(null);
  const update = useUpdateManualSeries(media.id);

  function set(patch: Partial<EpisodeFields>) {
    setNotice(null);
    setF((prev) => ({ ...prev, ...patch }));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const checked = episodePatch(media, out, f);
    setErrors(checked.errors);
    setNotice(null);
    if (!checked.body) {
      if (Object.keys(checked.errors).length === 0) setNotice("Nothing has changed.");
      return;
    }
    update.mutate(checked.body, {
      onSuccess: (saved) => {
        setF(episodeFields(saved, episodesOut(saved.units)));
        setNotice("Saved.");
      },
    });
  }

  const field = (
    id: string,
    label: string,
    value: string,
    onChange: (v: string) => void,
    options: {
      help?: string;
      error?: string;
      inputMode?: "numeric";
      maxLength?: number;
      select?: { value: string; label: string }[];
    } = {},
  ): ReactNode => {
    const helpId = `${id}-help`;
    const errorId = `${id}-error`;
    const describedBy = [options.help ? helpId : null, options.error ? errorId : null].filter(Boolean).join(" ");
    const common = {
      id,
      value,
      onChange: (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) => onChange(e.target.value),
      "aria-invalid": options.error ? true : undefined,
      "aria-describedby": describedBy || undefined,
      className: input,
    };
    return (
      <div className="flex flex-col gap-1 text-sm">
        <label htmlFor={id} className="font-medium">
          {label}
        </label>
        {options.select ? (
          <select {...common}>
            {options.select.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        ) : (
          <input type="text" inputMode={options.inputMode} maxLength={options.maxLength} {...common} />
        )}
        {options.help && (
          <p id={helpId} className={hint}>
            {options.help}
          </p>
        )}
        {options.error && (
          <p id={errorId} className="text-red-700 dark:text-red-300">
            {options.error}
          </p>
        )}
      </div>
    );
  };

  return (
    <Section id="episodes-heading" title="Episodes" defaultOpen>
      <form onSubmit={submit} aria-label="Episode counts" className="space-y-4" noValidate>
        <p className={hint}>
          Counts only go up: an episode that is out stays, so progress is kept. Enter the new count for a season.
          A season name is optional; a blank name removes it.
        </p>

        <div className="grid gap-4 sm:grid-cols-2">
          {field("ep-announced-total", "Announced total", f.announcedTotal, (v) => set({ announcedTotal: v }), {
            inputMode: "numeric",
            help: "Blank means the total is not known yet.",
            error: errors.announcedTotal,
          })}
          {field("ep-status", "Status", f.status, (v) => set({ status: v }), {
            select: SERIES_STATUSES,
          })}
        </div>

        {seasons.length > 0 && (
          <div className="grid gap-4 sm:grid-cols-2">
            {seasons.map((n) => {
              const id = `ep-season-${n}`;
              const current = out.get(n) ?? 0;
              const stored = storedSeasonName(media.season_names, n);
              return (
                <div key={n} className="space-y-3">
                  {field(id, `${seasonName(n, stored)} episodes out`, f.seasons[n] ?? "", (v) =>
                    set({ seasons: { ...f.seasons, [n]: v } }),
                    {
                      inputMode: "numeric",
                      help: `Now ${current}.`,
                      error: errors[`season-${n}`],
                    },
                  )}
                  {field(`ep-season-name-${n}`, `Season ${n} name`, f.names[n] ?? "", (v) =>
                    set({ names: { ...f.names, [n]: v } }),
                    {
                      help: "Optional.",
                      error: errors[`name-${n}`],
                      maxLength: MAX_SEASON_NAME,
                    },
                  )}
                </div>
              );
            })}
          </div>
        )}

        <fieldset className="space-y-2 rounded-lg border border-dashed border-slate-300 p-3 dark:border-slate-700">
          <legend className="px-1 text-sm font-medium">Add a season</legend>
          <div className="grid gap-4 sm:grid-cols-2">
            {field("ep-new-season-number", "Season number", f.newSeasonNumber, (v) => set({ newSeasonNumber: v }), {
              inputMode: "numeric",
              error: errors.newSeasonNumber,
            })}
            {field("ep-new-season-episodes", "Episodes out", f.newSeasonEpisodes, (v) => set({ newSeasonEpisodes: v }), {
              inputMode: "numeric",
              error: errors.newSeasonEpisodes,
            })}
            {field("ep-new-season-name", "Season name", f.newSeasonName, (v) => set({ newSeasonName: v }), {
              help: "Optional.",
              error: errors.newSeasonName,
              maxLength: MAX_SEASON_NAME,
            })}
          </div>
        </fieldset>

        {update.isError && (
          <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
            {errorMessage(update.error, "Could not save the episodes")}
          </p>
        )}
        {notice && !update.isError && <p role="status" className={hint}>{notice}</p>}

        <button type="submit" disabled={update.isPending} className={primary}>
          {update.isPending ? "Saving..." : "Save episodes"}
        </button>
      </form>
    </Section>
  );
}
