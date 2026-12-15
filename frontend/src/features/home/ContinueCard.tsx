import { useState } from "react";
import { Link } from "react-router-dom";
import { mediaType } from "@/config/mediaTypes";
import { formatProgress } from "@/features/library/progress";
import { entryMeta } from "@/features/library/meta";
import { ProgressBar } from "@/features/library/ProgressBar";
import { type ContinueItem } from "./api";
import { nextLabel } from "./labels";
import { useModulePath } from "@/modules/useCurrentModule";

function Cover({ url, title }: { url: string | null; title: string }) {
  const [failed, setFailed] = useState(false);
  const box = "h-24 w-16 shrink-0 rounded";
  if (!url || failed) {
    return (
      <div
        aria-hidden="true"
        className={`${box} flex items-center justify-center bg-slate-200 text-2xl font-semibold text-slate-400 dark:bg-slate-800 dark:text-slate-600`}
      >
        {title.charAt(0).toUpperCase()}
      </div>
    );
  }
  return <img src={url} alt="" loading="lazy" onError={() => setFailed(true)} className={`${box} object-cover`} />;
}

interface Props {
  item: ContinueItem;
  onStep: (item: ContinueItem) => void;
  busy: boolean;
}

/** A compact "pick up where you left off" card with a one-tap +1 for the next unit. */
export function ContinueCard({ item, onStep, busy }: Props) {
  const mp = useModulePath();
  const { entry } = item;
  const title = entry.media.title;
  const type = mediaType(entry.media.media_type);
  const label = nextLabel(item);
  // A book has no releases, so it never shows a "behind" count.
  const behind = item.behind > 1 && entry.media.media_type !== "book";
  return (
    <li
      data-testid="continue-card"
      className="flex gap-3 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900"
    >
      <Link to={mp(`/media/${entry.media.id}`)} tabIndex={-1} aria-hidden="true">
        <Cover url={entry.media.cover_url} title={title} />
      </Link>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <Link
              to={mp(`/media/${entry.media.id}`)}
              className="line-clamp-2 font-medium hover:text-brand-600 focus-visible:underline dark:hover:text-brand-500"
            >
              {title}
            </Link>
            <p className="text-xs text-slate-500 dark:text-slate-400">{entryMeta(entry)}</p>
          </div>
          {behind && (
            <span
              data-testid="behind-badge"
              className="shrink-0 rounded bg-amber-100 px-1.5 py-0.5 text-xs font-semibold text-amber-800 dark:bg-amber-900/60 dark:text-amber-200"
            >
              {item.behind} behind
            </span>
          )}
        </div>
        <p data-testid="next-label" className="truncate text-sm text-slate-700 dark:text-slate-200" title={label}>
          <span className="text-slate-500 dark:text-slate-400">Next: </span>
          {label}
        </p>
        {entry.media.media_type === "book" && (
          <p data-testid="page-progress" className="text-sm text-slate-500 dark:text-slate-400">
            {formatProgress(entry)}
          </p>
        )}
        <ProgressBar entry={entry} />
        <div className="mt-auto flex justify-end pt-1">
          <button
            type="button"
            disabled={busy}
            onClick={() => onStep(item)}
            aria-label={type.single ? `Mark ${title} as watched` : `Mark ${label} of ${title} as ${type.verb.toLowerCase()}`}
            className="min-h-12 min-w-20 rounded-md bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {type.single ? "Watched" : "+1"}
          </button>
        </div>
      </div>
    </li>
  );
}
