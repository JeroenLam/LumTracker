import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { errorMessage } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { mediaType } from "@/config/mediaTypes";
import { useDebouncedValue } from "@/features/search/useDebouncedValue";
import { useSearch } from "@/features/search/api";
import { useRelink, type MediaDetail, type SearchResult } from "./api";
import { useModulePath } from "@/modules/useCurrentModule";

const btn =
  "rounded-md px-3 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 disabled:opacity-50";
const primary = `${btn} bg-brand-500 text-white hover:bg-brand-600`;
const secondary = `${btn} border border-slate-300 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800`;

/**
 * "Wrong match?": search the providers for the right work, preview what re-linking would do
 * (units carried over, units that cannot be, a merge with an existing entry) and confirm.
 */
export function RelinkPanel({ media, entryId, onClose }: { media: MediaDetail; entryId: number; onClose: () => void }) {
  const mp = useModulePath();
  const [text, setText] = useState(media.title);
  const q = useDebouncedValue(text.trim(), 300);
  const search = useSearch(q, media.media_type);
  const [picked, setPicked] = useState<SearchResult | null>(null);
  const relink = useRelink(media.id, entryId);
  const navigate = useNavigate();

  const preview = relink.data?.dry_run ? relink.data : null;
  const unit = mediaType(media.media_type).unit;
  const candidates = (search.data?.results ?? []).filter((r) => r.media_id !== media.id);

  function pick(result: SearchResult) {
    setPicked(result);
    relink.mutate({ result, dry_run: true });
  }

  function confirm() {
    if (!picked || !preview) return;
    relink.mutate(
      { result: picked, merge: preview.requires_merge },
      { onSuccess: (out) => navigate(mp(`/media/${out.target.id}`)) },
    );
  }

  return (
    <section aria-label="Fix wrong match" className="space-y-3 rounded-md border border-amber-300 p-3 dark:border-amber-700">
      <h3 className="font-semibold">Pick the right work</h3>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Your status, score, notes and progress move with the entry.
      </p>
      <label className="block text-sm">
        Search
        <input
          type="search"
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setPicked(null);
            relink.reset();
          }}
          className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900"
        />
      </label>

      {!picked && (
        <>
          {search.isFetching && <Spinner label="Searching" />}
          {search.isError && <p role="alert">{errorMessage(search.error, "Search failed")}</p>}
          {search.data && candidates.length === 0 && !search.isFetching && <p className="text-sm">No other matches.</p>}
          <ul aria-label="Candidates" className="space-y-1">
            {candidates.map((r) => (
              <li key={`${r.media_id ?? ""}:${r.sources[0]?.provider}:${r.sources[0]?.external_id}`}>
                <button
                  type="button"
                  className="w-full rounded-md border border-slate-200 px-3 py-2 text-left text-sm hover:bg-slate-100 dark:border-slate-800 dark:hover:bg-slate-800"
                  onClick={() => pick(r)}
                  aria-label={`Link to ${r.title}${r.year ? ` (${r.year})` : ""}`}
                >
                  <span className="font-medium">{r.title}</span>
                  {r.year ? <span className="text-slate-500"> ({r.year})</span> : null}
                  {r.in_library ? <span className="ml-2 text-xs text-emerald-700 dark:text-emerald-400">In library</span> : null}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      {picked && relink.isPending && !preview && <Spinner label="Checking" />}
      {picked && relink.isError && (
        <>
          <ErrorMessage error={relink.error} />
          <button type="button" className={secondary} onClick={() => { setPicked(null); relink.reset(); }}>
            Choose another
          </button>
        </>
      )}

      {picked && preview && (
        <div role="region" aria-label="Re-link preview" className="space-y-2 text-sm">
          <p>
            Link this entry to <strong>{preview.target.title}</strong> instead of <strong>{media.title}</strong>.
          </p>
          <p>
            {preview.units_mapped} watched/read {preview.units_mapped === 1 ? unit.singular : unit.plural} carry over; progress{" "}
            {preview.progress_before}
            {preview.progress_clamped ? ` becomes ${preview.progress_after} (the new work has fewer ${unit.plural})` : " is kept"}.
          </p>
          {preview.unmapped_units.length > 0 && (
            <div role="alert" className="rounded-md bg-amber-50 p-2 text-amber-900 dark:bg-amber-950 dark:text-amber-200">
              {preview.unmapped_units.length} marked {preview.unmapped_units.length === 1 ? "unit has" : "units have"} no match on the
              new work and will not be marked:{" "}
              {preview.unmapped_units
                .slice(0, 10)
                .map((u) => (u.season_number ? `S${u.season_number} #${u.number}` : `#${u.number}`))
                .join(", ")}
              {preview.unmapped_units.length > 10 ? ", ..." : ""}
            </div>
          )}
          {preview.requires_merge && (
            <div role="alert" className="rounded-md bg-amber-50 p-2 text-amber-900 dark:bg-amber-950 dark:text-amber-200">
              You already track {preview.target.title}. The two entries will be merged: progress is combined, the higher
              values are kept and notes are joined. Nothing is lost.
            </div>
          )}
          <div className="flex gap-2">
            <button type="button" className={primary} disabled={relink.isPending} onClick={confirm}>
              {preview.requires_merge ? "Merge and re-link" : "Re-link"}
            </button>
            <button type="button" className={secondary} onClick={() => { setPicked(null); relink.reset(); }}>
              Choose another
            </button>
          </div>
        </div>
      )}

      <button type="button" className={secondary} onClick={onClose}>
        Cancel
      </button>
    </section>
  );
}
