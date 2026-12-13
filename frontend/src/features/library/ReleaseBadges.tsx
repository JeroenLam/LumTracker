import type { Entry } from "./api";
import {
  behindCount,
  isCaughtUp,
  latestChapter,
  nextBadge,
  showsLatestChapter,
} from "./release";

const base = "whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium";

/** "3 behind", amber. */
export function BehindBadge({
  count,
  label = "behind",
}: {
  count: number;
  label?: string;
}) {
  if (count <= 0) return null;
  return (
    <span
      data-testid="behind-badge"
      title={`${count} ${label}`}
      className={`${base} bg-amber-100 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100`}
    >
      {count} {label}
    </span>
  );
}

/** "ch. 1123 (MangaUpdates, 2 days ago)": the newest released chapter, its source and age. */
export function LatestChapterBadge({
  media,
  now,
}: {
  media: Entry["media"];
  now?: Date;
}) {
  const info = latestChapter(media, now ?? new Date());
  if (!info) return null;
  return (
    <span
      data-testid="latest-chapter-badge"
      title={`Latest released chapter: ${info.detail}`}
      className="py-0.5 text-xs text-slate-600 dark:text-slate-300"
    >
      {info.detail}
    </span>
  );
}

/**
 * Behind / caught-up / next-release badges of one entry. The relative time is computed when
 * this renders (no timer), so it is as fresh as the last render or remount.
 */
export function ReleaseBadges({ entry, now }: { entry: Entry; now?: Date }) {
  const behind = behindCount(entry);
  const next = nextBadge(entry, now ?? new Date());
  const caughtUp = behind === 0 && isCaughtUp(entry);
  const latest = showsLatestChapter(entry);
  if (behind === 0 && !caughtUp && !next && !latest) return null;
  return (
    <>
      <BehindBadge count={behind} />
      {latest && <LatestChapterBadge media={entry.media} now={now} />}
      {caughtUp && (
        <span
          data-testid="caught-up-badge"
          className="whitespace-nowrap py-0.5 pr-1.5 text-xs font-medium text-emerald-700 dark:text-emerald-400"
        >
          caught up
        </span>
      )}
      {next && (
        <span
          data-testid="next-release-badge"
          title={next.detail}
          className={`${base} bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200`}
        >
          {next.text}
          <span className="sr-only">, {next.exact}</span>
        </span>
      )}
    </>
  );
}
