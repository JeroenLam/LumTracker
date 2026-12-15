import { Section } from "@/components/Section";
import { useState, type FormEvent } from "react";
import { RelinkPanel } from "./RelinkPanel";
import { BookProgress } from "./BookProgress";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { mediaType } from "@/config/mediaTypes";
import {
  SCORE_OPTIONS,
  scoreToStars,
  starsToScore,
} from "@/features/library/score";
import { STATUSES, type LibraryStatus } from "@/features/library/statuses";
import type { UseQueryResult } from "@tanstack/react-query";
import {
  useAddEntry,
  useRemoveEntry,
  useUpdateEntryDetail,
  type EntryDetail,
  type MediaDetail,
} from "./api";

const field =
  "w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900";
const btn =
  "rounded-md px-3 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 disabled:opacity-50";
const primary = `${btn} bg-brand-500 text-white hover:bg-brand-600`;
const secondary = `${btn} border border-slate-300 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800`;

export function LibraryPanel({
  media,
  entry,
}: {
  media: MediaDetail;
  entry: UseQueryResult<EntryDetail>;
}) {
  return (
    <Section
      id="library-heading"
      title="Your library"
      defaultOpen
      className="space-y-3 rounded-lg border border-slate-200 p-4 dark:border-slate-800"
    >
      {media.library_entry_id === null ? (
        <AddForm media={media} />
      ) : entry.isPending ? (
        <Spinner label="Loading entry" />
      ) : entry.isError ? (
        <ErrorMessage error={entry.error} />
      ) : (
        <>
          {media.media_type === "book" && (
            <BookProgress key={`pages-${entry.data.updated_at}`} media={media} entry={entry.data} />
          )}
          <EditForm key={entry.data.updated_at} media={media} entry={entry.data} />
        </>
      )}
    </Section>
  );
}

function AddForm({ media }: { media: MediaDetail }) {
  const [status, setStatus] = useState<LibraryStatus>("planning");
  const add = useAddEntry(media.id);
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate(status);
      }}
    >
      <label className="block text-sm">
        Status
        <select
          className={`${field} mt-1`}
          value={status}
          onChange={(e) => setStatus(e.target.value as LibraryStatus)}
        >
          {STATUSES.map((s) => (
            <option key={s.id} value={s.id}>
              {s.label}
            </option>
          ))}
        </select>
      </label>
      {add.isError && <ErrorMessage error={add.error} />}
      <button type="submit" className={primary} disabled={add.isPending}>
        Add to library
      </button>
    </form>
  );
}

function EditForm({
  media,
  entry,
}: {
  media: MediaDetail;
  entry: EntryDetail;
}) {
  const type = mediaType(media.media_type);
  const unit = type.unit;
  const update = useUpdateEntryDetail(media.id, entry.id);
  const remove = useRemoveEntry(media.id, entry.id);
  const [status, setStatus] = useState<LibraryStatus>(entry.status);
  const [score, setScore] = useState(String(scoreToStars(entry.score) ?? ""));
  const [progress, setProgress] = useState(String(entry.progress));
  const [repeat, setRepeat] = useState(String(entry.repeat_count));
  const [started, setStarted] = useState(entry.started_on ?? "");
  const [completed, setCompleted] = useState(entry.completed_on ?? "");
  const [notes, setNotes] = useState(entry.notes ?? "");
  const [confirming, setConfirming] = useState(false);
  const [relinking, setRelinking] = useState(false);

  function submit(e: FormEvent) {
    e.preventDefault();
    update.mutate({
      status,
      score: score === "" ? null : starsToScore(Number(score)),
      progress: Number(progress) || 0,
      repeat_count: Number(repeat) || 0,
      started_on: started || null,
      completed_on: completed || null,
      notes: notes || null,
    });
  }

  return (
    <>
      <form className="space-y-3" onSubmit={submit}>
        <div className="grid grid-cols-2 gap-3">
          <label className="block text-sm">
            Status
            <select
              className={`${field} mt-1`}
              value={status}
              onChange={(e) => setStatus(e.target.value as LibraryStatus)}
            >
              {STATUSES.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-sm">
            Score
            <select
              className={`${field} mt-1`}
              value={score}
              onChange={(e) => setScore(e.target.value)}
            >
              <option value="">No score</option>
              {SCORE_OPTIONS.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          {media.media_type === "book" ? null : type.single ? (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="size-4 accent-brand-500"
                checked={Number(progress) >= 1}
                onChange={(e) => setProgress(e.target.checked ? "1" : "0")}
              />
              Watched
            </label>
          ) : (
            <label className="block text-sm">
              Progress ({unit.plural}
              {media.unit_count ? ` of ${media.unit_count}` : ""})
              <input
                type="number"
                min={0}
                className={`${field} mt-1`}
                value={progress}
                onChange={(e) => setProgress(e.target.value)}
              />
            </label>
          )}
          <label className="block text-sm">
            Repeat count
            <input
              type="number"
              min={0}
              className={`${field} mt-1`}
              value={repeat}
              onChange={(e) => setRepeat(e.target.value)}
            />
          </label>
          <label className="block text-sm">
            Started
            <input
              type="date"
              className={`${field} mt-1`}
              value={started}
              onChange={(e) => setStarted(e.target.value)}
            />
          </label>
          <label className="block text-sm">
            {media.media_type === "book" ? "Finished" : "Completed"}
            <input
              type="date"
              className={`${field} mt-1`}
              value={completed}
              onChange={(e) => setCompleted(e.target.value)}
            />
          </label>
        </div>
        <label className="block text-sm">
          Notes
          <textarea
            rows={3}
            maxLength={10000}
            className={`${field} mt-1`}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </label>
        {update.isError && <ErrorMessage error={update.error} />}
        {update.isSuccess && !update.isPending && (
          <p
            role="status"
            className="text-sm text-green-700 dark:text-green-400"
          >
            Saved
          </p>
        )}
        {remove.isError && <ErrorMessage error={remove.error} />}
        <div className="flex flex-wrap items-center gap-2">
          <button type="submit" className={primary} disabled={update.isPending}>
            Save
          </button>
          <button
            type="button"
            className={secondary}
            onClick={() => setRelinking(true)}
            aria-expanded={relinking}
          >
            Wrong match?
          </button>
          {confirming ? (
            <span
              role="group"
              aria-label="Confirm removal"
              className="flex items-center gap-2 text-sm"
            >
              Remove from your library?
              <button
                type="button"
                className={`${btn} bg-red-600 text-white hover:bg-red-700`}
                disabled={remove.isPending}
                onClick={() => remove.mutate()}
              >
                Yes, remove
              </button>
              <button
                type="button"
                className={secondary}
                onClick={() => setConfirming(false)}
              >
                Cancel
              </button>
            </span>
          ) : (
            <button
              type="button"
              className={secondary}
              onClick={() => setConfirming(true)}
            >
              Remove from library
            </button>
          )}
        </div>
      </form>
      {relinking && (
        <RelinkPanel
          media={media}
          entryId={entry.id}
          onClose={() => setRelinking(false)}
        />
      )}
    </>
  );
}
