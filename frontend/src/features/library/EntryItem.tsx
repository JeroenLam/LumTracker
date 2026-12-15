import { memo, useState } from "react";
import { Link } from "react-router-dom";
import { useIsMobile } from "@/ui/useUiMode";
import { usePrefetchMedia } from "@/features/media/api";
import { mediaType } from "@/config/mediaTypes";
import type { Entry, EntryPatch } from "./api";
import { atMax, formatProgress } from "./progress";
import { entryAuthors, entryMeta } from "./meta";
import { ReleaseBadges } from "./ReleaseBadges";
import { hasReleaseBadges } from "./release";
import { EntryProgress } from "./SegmentedProgress";
import { SeasonsExpander } from "./SeasonRows";
import {
  formatScore,
  scoreToStars,
  SCORE_OPTIONS,
  starsToScore,
} from "./score";
import { STATUSES, type LibraryStatus } from "./statuses";
import { statusTint } from "./statusTint";
import type { ViewMode } from "./useViewMode";
import { useModulePath } from "@/modules/useCurrentModule";

const control =
  "rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900";

function Cover({
  entry,
  className,
  eager,
}: {
  entry: Entry;
  className: string;
  eager?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const url = entry.media.cover_url;
  if (!url || failed) {
    return (
      <div
        aria-hidden="true"
        className={`${className} flex items-center justify-center bg-slate-200 text-2xl font-semibold text-slate-400 dark:bg-slate-800 dark:text-slate-600`}
      >
        {entry.media.title.charAt(0).toUpperCase()}
      </div>
    );
  }
  return (
    <img
      src={url}
      alt=""
      loading={eager ? "eager" : "lazy"}
      decoding="async"
      width={200}
      height={300}
      onError={() => setFailed(true)}
      className={`${className} object-cover`}
    />
  );
}

function ScoreBadge({ score }: { score: number | null }) {
  if (score === null) return null;
  return (
    <span
      title="Score"
      className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-semibold text-amber-800 dark:bg-amber-900/60 dark:text-amber-200"
    >
      ★ {formatScore(score)}
    </span>
  );
}

interface Props {
  entry: Entry;
  view: ViewMode;
  onUpdate: (id: number, patch: EntryPatch) => void;
  /** Offline: only the quick +1 (which is queued) stays enabled. */
  readOnly?: boolean;
  /** Above the fold: load the cover right away instead of lazily. */
  eager?: boolean;
}

/** Memoized: a tab switch or a +1 on one entry re-renders only the cards whose data changed. */
export const EntryItem = memo(function EntryItem({
  entry,
  view,
  onUpdate,
  readOnly = false,
  eager = false,
}: Props) {
  const mp = useModulePath();
  const title = entry.media.title;
  const type = mediaType(entry.media.media_type);
  const max = atMax(entry);
  const stars = scoreToStars(entry.score);
  const mobile = useIsMobile();
  const touch = mobile ? " min-h-11" : "";

  const plusOne = (
      <button
        type="button"
        disabled={max}
        onClick={() => onUpdate(entry.id, { progress: entry.progress + 1 })}
        aria-label={
          type.single
            ? `Mark ${title} as watched`
            : `Add one ${type.unit.singular} to ${title}`
        }
        className={`rounded-md bg-brand-600 px-2.5 py-1 text-sm font-medium text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-40${
          mobile ? " min-h-12 min-w-12 text-base" : ""
        }`}
      >
        {type.single ? "Watched" : "+1"}
      </button>
  );

  const selects = (
    <>
      <select
        aria-label={`Score for ${title}`}
        value={stars ?? ""}
        onChange={(e) =>
          onUpdate(entry.id, {
            score:
              e.target.value === ""
                ? null
                : starsToScore(Number(e.target.value)),
          })
        }
        disabled={readOnly}
        title={readOnly ? "Unavailable offline" : undefined}
        className={`${control}${touch}${mobile ? " min-w-0 flex-1" : ""}`}
      >
        <option value="">No score</option>
        {SCORE_OPTIONS.map((s) => (
          <option key={s} value={s}>
            {s}
          </option>
        ))}
      </select>
      <select
        aria-label={`Status for ${title}`}
        value={entry.status}
        onChange={(e) =>
          onUpdate(entry.id, { status: e.target.value as LibraryStatus })
        }
        disabled={readOnly}
        title={readOnly ? "Unavailable offline" : undefined}
        className={`${control}${touch}${mobile ? " min-w-0 flex-1" : ""}`}
      >
        {STATUSES.map((s) => (
          <option key={s.id} value={s.id}>
            {s.label}
          </option>
        ))}
      </select>
    </>
  );

  const controls = (
    <div className="flex flex-wrap items-center gap-2">
      {plusOne}
      {selects}
    </div>
  );

  const authors = entryAuthors(entry);
  const authorLine = authors ? (
    <p data-testid="entry-authors" className="truncate text-sm text-slate-500">
      by {authors}
    </p>
  ) : null;
  const intent = usePrefetchMedia(entry.media.id);
  const heading = (
    <Link
      to={mp(`/media/${entry.media.id}`)}
      {...intent}
      className="line-clamp-2 font-medium hover:text-brand-600 focus-visible:underline dark:hover:text-brand-500"
    >
      {title}
    </Link>
  );

  const tint = statusTint(entry.status);

  if (mobile) {
    return (
      <li className={`rounded-lg border p-3 ${tint}`}>
        <div className="flex items-center gap-3">
          <Cover eager={eager} entry={entry} className="h-20 w-14 shrink-0 rounded" />
          <div className="min-w-0 flex-1 space-y-1">
            {heading}
            {authorLine}
            <p className="text-sm text-slate-500">
              <span data-testid="entry-meta">{entryMeta(entry)}</span> ·{" "}
              <span data-testid="progress">{formatProgress(entry)}</span>{" "}
              <ScoreBadge score={entry.score} />
            </p>
            {hasReleaseBadges(entry) && (
              <div
                data-testid="release-badges"
                className="flex min-h-5 flex-wrap items-center gap-1"
              >
                <ReleaseBadges entry={entry} />
              </div>
            )}
            <EntryProgress entry={entry} />
          </div>
          {plusOne}
        </div>
        <div className="mt-2 flex gap-2">{selects}</div>
        <div className="mt-2">
          <SeasonsExpander entry={entry} readOnly={readOnly} />
        </div>
      </li>
    );
  }

  if (view === "list") {
    return (
      <li className={`flex flex-col gap-3 rounded-lg border p-3 sm:flex-row sm:items-center ${tint}`}>
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <Cover eager={eager} entry={entry} className="h-20 w-14 shrink-0 rounded" />
          <div className="min-w-0">
            {heading}
            {authorLine}
            <p className="text-sm text-slate-500">
              <span data-testid="entry-meta">{entryMeta(entry)}</span> ·{" "}
              <span data-testid="progress">{formatProgress(entry)}</span>{" "}
              <ScoreBadge score={entry.score} />
            </p>
            {hasReleaseBadges(entry) && (
              <div
                data-testid="release-badges"
                className="mt-1 flex min-h-5 flex-wrap items-center gap-1"
              >
                <ReleaseBadges entry={entry} />
              </div>
            )}
            <div className="mt-1.5 w-full max-w-xs">
              <EntryProgress entry={entry} />
            </div>
            <div className="mt-2">
              <SeasonsExpander entry={entry} readOnly={readOnly} />
            </div>
          </div>
        </div>
        {controls}
      </li>
    );
  }

  return (
    <li className={`flex flex-col overflow-hidden rounded-lg border ${tint}`}>
      <div className="relative">
        <Cover eager={eager} entry={entry} className="aspect-[2/3] w-full" />
        <span className="absolute left-2 top-2 rounded bg-black/60 px-1.5 py-0.5 text-xs text-white">
          {type.label}
        </span>
        <span className="absolute right-2 top-2">
          <ScoreBadge score={entry.score} />
        </span>
      </div>
      <div className="flex flex-1 flex-col gap-2 p-3">
        {heading}
        {authorLine}
        <p data-testid="entry-meta" className="-mt-1 text-xs text-slate-500">
          {entryMeta(entry)}
        </p>
        <p data-testid="progress" className="text-sm text-slate-500">
          {formatProgress(entry)}
        </p>
        {hasReleaseBadges(entry) && (
          <div
            data-testid="release-badges"
            className="flex min-h-5 flex-wrap items-center gap-1"
          >
            <ReleaseBadges entry={entry} />
          </div>
        )}
        <EntryProgress entry={entry} />
        <div className="mt-auto">{controls}</div>
        <SeasonsExpander entry={entry} readOnly={readOnly} />
      </div>
    </li>
  );
});
