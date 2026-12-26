import { useState, type FormEvent } from "react";
import { errorMessage } from "@/api/client";
import { Section } from "@/components/Section";
import { useSetSeasonNames, type MediaDetail } from "./api";
import { MAX_SEASON_NAME, episodesOut } from "./manualSeries";
import { storedSeasonName } from "./units";

const input =
  "min-h-11 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-base dark:border-slate-700 dark:bg-slate-900";
const primary =
  "inline-flex min-h-11 items-center justify-center rounded-md bg-brand-600 px-4 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500";
const hint = "text-sm text-slate-600 dark:text-slate-400";

/** The season numbers an anime or series has: those with episodes, plus any already named (not specials). */
function nameableSeasons(media: Pick<MediaDetail, "units" | "season_names">): number[] {
  const numbers = new Set<number>(episodesOut(media.units).keys());
  for (const key of Object.keys(media.season_names ?? {})) numbers.add(Number(key));
  return [...numbers].filter((n) => Number.isInteger(n) && n >= 1).sort((a, b) => a - b);
}

/**
 * Names for the seasons of an anime or series: one field per season, shown on every anime and
 * series page. Only changed names are sent (`PUT /api/media/{id}/season-names`); a blank name clears
 * it. Episodes are never changed here.
 */
export function SeasonNamesEditor({ media }: { media: MediaDetail }) {
  const seasons = nameableSeasons(media);
  const [names, setNames] = useState<Record<number, string>>(() => initial(media, seasons));
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const save = useSetSeasonNames(media.id);

  if (seasons.length === 0) return null;

  function submit(e: FormEvent) {
    e.preventDefault();
    setNotice(null);
    setError(null);
    const changed: { number: number; name: string | null }[] = [];
    for (const n of seasons) {
      const name = (names[n] ?? "").trim();
      if (name.length > MAX_SEASON_NAME) {
        setError(`Season ${n}: the name can be at most ${MAX_SEASON_NAME} characters.`);
        return;
      }
      if (name !== (storedSeasonName(media.season_names, n) ?? "")) {
        changed.push({ number: n, name: name || null });
      }
    }
    if (changed.length === 0) {
      setNotice("Nothing has changed.");
      return;
    }
    save.mutate(
      { seasons: changed },
      {
        onSuccess: (saved) => {
          setNames(initial(saved, nameableSeasons(saved)));
          setNotice("Saved.");
        },
      },
    );
  }

  return (
    <Section id="season-names-heading" title="Season names" defaultOpen>
      <form onSubmit={submit} aria-label="Season names" className="space-y-4" noValidate>
        <p className={hint}>A season name is optional. A blank name removes it, and the season is shown as Season N again.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          {seasons.map((n) => {
            const id = `sn-${n}`;
            return (
              <div key={n} className="flex flex-col gap-1 text-sm">
                <label htmlFor={id} className="font-medium">
                  Season {n} name
                </label>
                <input
                  id={id}
                  type="text"
                  maxLength={MAX_SEASON_NAME}
                  value={names[n] ?? ""}
                  onChange={(e) => {
                    setNotice(null);
                    setNames((prev) => ({ ...prev, [n]: e.target.value }));
                  }}
                  className={input}
                />
              </div>
            );
          })}
        </div>
        {save.isError && (
          <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
            {errorMessage(save.error, "Could not save the season names")}
          </p>
        )}
        {error && (
          <p role="alert" className="text-sm text-red-700 dark:text-red-300">
            {error}
          </p>
        )}
        {notice && !save.isError && !error && <p role="status" className={hint}>{notice}</p>}
        <button type="submit" disabled={save.isPending} className={primary}>
          {save.isPending ? "Saving..." : "Save season names"}
        </button>
      </form>
    </Section>
  );
}

function initial(media: Pick<MediaDetail, "season_names">, seasons: number[]): Record<number, string> {
  const out: Record<number, string> = {};
  for (const n of seasons) out[n] = storedSeasonName(media.season_names, n) ?? "";
  return out;
}
