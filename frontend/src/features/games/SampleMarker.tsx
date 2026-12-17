import { Tip } from "./DataTable";
import { isLowSample, LOW_SAMPLE_MIN_DECIDED } from "./sampleSize";
import { pct } from "./statsFormat";

/** Muted styling for a rate that rests on few decided plays. Colour is not the only cue: the marker is text. */
const MUTED_RATE = "text-slate-500 dark:text-slate-400";

/** The "few plays" marker with its explanation; renders nothing at or above the threshold. */
export function LowSample({ decided }: { decided: number | null }) {
  if (decided === null || !isLowSample(decided)) return null;
  return (
    <span className="ml-1.5 inline-flex items-center gap-1 align-middle">
      <span className="rounded border border-dashed border-slate-400 px-1.5 text-xs font-medium text-slate-700 dark:border-slate-500 dark:text-slate-300">
        few plays
      </span>
      <Tip label="Why is this marked few plays?">
        Based on {decided} decided {decided === 1 ? "play" : "plays"}, fewer than {LOW_SAMPLE_MIN_DECIDED}. This win
        rate is not reliable yet and can change a lot with a few more plays. The figure itself is unchanged.
      </Tip>
    </span>
  );
}

/**
 * A win rate with its low-sample treatment: muted text and the "few plays" marker when the rate rests
 * on fewer than `LOW_SAMPLE_MIN_DECIDED` decided plays. `decided` is wins + losses + draws (or the
 * API's `decided_plays`); `null` when the API does not give it.
 */
export function RateText({
  rate,
  decided,
  label,
}: {
  rate: number | null;
  decided: number | null;
  /** Words after the figure, such as " win rate"; the marker goes after them. */
  label?: string;
}) {
  const low = isLowSample(decided);
  return (
    <span className={low ? MUTED_RATE : undefined}>
      {pct(rate)}
      {label}
      {low && <LowSample decided={decided} />}
    </span>
  );
}
