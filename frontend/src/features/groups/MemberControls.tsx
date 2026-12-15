import { Link } from "react-router-dom";
import { mediaType } from "@/config/mediaTypes";
import type { Entry, EntryPatch } from "@/features/library/api";
import { atMax, formatProgress } from "@/features/library/progress";
import { entryMeta } from "@/features/library/meta";
import { ReleaseBadges } from "@/features/library/ReleaseBadges";
import { EntryProgress } from "@/features/library/SegmentedProgress";
import {
  formatScore,
  scoreToStars,
  SCORE_OPTIONS,
  starsToScore,
} from "@/features/library/score";
import { STATUSES, type LibraryStatus } from "@/features/library/statuses";
import { useRemoveMember } from "./api";
import { field, small } from "./ui";
import { useModulePath } from "@/modules/useCurrentModule";

/**
 * Progress bar plus in-place editing of one group member's library entry: progress -/+, status,
 * score, a link to the media page and removal from the group. Edits go through the same entry
 * mutation as the library cards, so every group total refreshes afterwards.
 */
export function MemberControls({
  groupId,
  entry,
  readOnly,
  onUpdate,
}: {
  groupId: number;
  entry: Entry;
  readOnly: boolean;
  onUpdate: (id: number, patch: EntryPatch) => void;
}) {
  const mp = useModulePath();
  const remove = useRemoveMember(groupId);
  const title = entry.media.title;
  const type = mediaType(entry.media.media_type);
  const stars = scoreToStars(entry.score);
  const offline = readOnly ? "Unavailable offline" : undefined;
  return (
    <div className="space-y-1.5">
      <EntryProgress entry={entry} />
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span data-testid="member-meta" className="text-xs text-slate-500">
          {entryMeta(entry)} ·
        </span>
        <span data-testid="member-progress" className="text-xs text-slate-500">
          {formatProgress(entry)}
        </span>
        {entry.score !== null && (
          <span
            title="Score"
            className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-semibold text-amber-800 dark:bg-amber-900/60 dark:text-amber-200"
          >
            ★ {formatScore(entry.score)}
          </span>
        )}
        <ReleaseBadges entry={entry} />
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          disabled={readOnly || entry.progress <= 0}
          title={offline}
          onClick={() => onUpdate(entry.id, { progress: entry.progress - 1 })}
          aria-label={
            type.single
              ? `Mark ${title} as not watched`
              : `Remove one ${type.unit.singular} from ${title}`
          }
          className={small}
        >
          {type.single ? "Unwatch" : "−1"}
        </button>
        <button
          type="button"
          disabled={atMax(entry)}
          onClick={() => onUpdate(entry.id, { progress: entry.progress + 1 })}
          aria-label={
            type.single
              ? `Mark ${title} as watched`
              : `Add one ${type.unit.singular} to ${title}`
          }
          className="rounded bg-brand-600 px-2 py-0.5 text-xs font-medium text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {type.single ? "Watched" : "+1"}
        </button>
        <select
          aria-label={`Status for ${title}`}
          value={entry.status}
          disabled={readOnly}
          title={offline}
          onChange={(e) =>
            onUpdate(entry.id, { status: e.target.value as LibraryStatus })
          }
          className={field}
        >
          {STATUSES.map((s) => (
            <option key={s.id} value={s.id}>
              {s.label}
            </option>
          ))}
        </select>
        <select
          aria-label={`Score for ${title}`}
          value={stars ?? ""}
          disabled={readOnly}
          title={offline}
          onChange={(e) =>
            onUpdate(entry.id, {
              score:
                e.target.value === ""
                  ? null
                  : starsToScore(Number(e.target.value)),
            })
          }
          className={field}
        >
          <option value="">No score</option>
          {SCORE_OPTIONS.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        <Link
          to={mp(`/media/${entry.media.id}`)}
          aria-label={`Open ${title}`}
          className={small}
        >
          Open
        </Link>
        <button
          type="button"
          disabled={readOnly || remove.isPending}
          title={offline}
          aria-label={`Remove ${title} from the group`}
          onClick={() => remove.mutate(entry.id)}
          className={small}
        >
          Remove
        </button>
      </div>
      {remove.isError && (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">
          Could not remove {title}.
        </p>
      )}
    </div>
  );
}
