import { seasonName } from "@/features/media/units";
import type { Entry } from "./api";
import { ProgressBar, ProgressMeter } from "./ProgressBar";
import { isMultiSeason, orderedSeasons, segmentShares } from "./seasons";

type SeasonsEntry = Pick<Entry, "seasons"> & {
  media: Pick<Entry["media"], "title">;
};

/** "S1" / "S2" / "SP" for the legend. */
function shortName(season: number): string {
  return season === 0 ? "SP" : `S${season}`;
}

/**
 * One progress segment per season (specials last and dimmer), widths proportional to the
 * episode counts. Uses each season's own `completed_count` / `unit_count`.
 */
export function SegmentedProgress({
  entry,
  legend = true,
}: {
  entry: SeasonsEntry;
  legend?: boolean;
}) {
  const seasons = orderedSeasons(entry.seasons ?? []);
  const shares = segmentShares(seasons);
  return (
    <div
      role="group"
      aria-label={`Progress by season for ${entry.media.title}`}
      className="w-full space-y-1"
    >
      <div className="flex w-full gap-1">
        {seasons.map((s, i) => {
          const name = seasonName(s.season_number, s.season_name);
          const text = `${name}: ${s.completed_count} of ${s.unit_count}`;
          return (
            <div
              key={s.season_number}
              data-testid="season-segment"
              title={text}
              style={{ flex: `${shares[i]} 1 0%` }}
              className={`min-w-2 ${s.season_number === 0 ? "opacity-60" : ""}`}
            >
              <ProgressMeter
                now={s.completed_count}
                max={s.unit_count}
                label={text}
              />
            </div>
          );
        })}
      </div>
      {legend && (
        <p
          aria-hidden="true"
          data-testid="season-legend"
          className="truncate text-[0.6875rem] leading-4 text-slate-500"
        >
          {seasons
            .map(
              (s) =>
                `${shortName(s.season_number)} ${s.completed_count}/${s.unit_count}`,
            )
            .join(" · ")}
        </p>
      )}
    </div>
  );
}

/** The entry's progress bar: one segment per season for multi-season series, else the single bar. */
export function EntryProgress({
  entry,
  legend,
}: {
  entry: Entry;
  legend?: boolean;
}) {
  return isMultiSeason(entry) ? (
    <SegmentedProgress entry={entry} legend={legend} />
  ) : (
    <ProgressBar entry={entry} />
  );
}
