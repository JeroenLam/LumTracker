import { Link } from "react-router-dom";
import { mediaType } from "@/config/mediaTypes";
import { unitsTotal } from "@/features/library/progress";
import { statusLabel } from "@/features/library/statuses";
import { useFranchise, type FranchisePart } from "./api";

function progressText(p: FranchisePart): string {
  if (!p.library) return "Not in your library";
  const total = unitsTotal(p.media);
  const done = `${p.library.progress}${total ? ` / ${total}` : ""}`;
  return `${statusLabel(p.library.status)} · ${done}`;
}

/**
 * The watch/read order of the franchise a work belongs to, with the user's progress per part.
 * Hidden for works that have no related works.
 */
export function FranchisePanel({ mediaId }: { mediaId: number }) {
  const franchise = useFranchise(mediaId);
  if (!franchise.data || franchise.data.parts.length < 2) return null;
  const f = franchise.data;
  return (
    <section aria-labelledby="franchise-heading" className="space-y-2">
      <h2 id="franchise-heading" className="text-lg font-semibold">
        Franchise
        <span className="ml-2 text-sm font-normal text-slate-500">
          {f.completed_parts} of {f.size} completed
        </span>
      </h2>
      <ol aria-label="Watch and read order" className="space-y-1 text-sm">
        {f.parts.map((p) => (
          <li
            key={p.media.id}
            aria-current={p.is_current ? "true" : undefined}
            className={`flex flex-wrap items-baseline gap-x-3 rounded-md px-2 py-1 ${
              p.is_current ? "bg-brand-100 font-medium dark:bg-slate-800" : ""
            }`}
          >
            <span className="w-6 text-right text-slate-500">{p.position}.</span>
            {p.is_current ? (
              <span>{p.media.title}</span>
            ) : (
              <Link to={`/media/${p.media.id}`} className="text-brand-600 underline dark:text-brand-500">
                {p.media.title}
              </Link>
            )}
            <span className="text-slate-500">{mediaType(p.media.media_type).label}</span>
            <span className="ml-auto text-slate-600 dark:text-slate-400">{progressText(p)}</span>
          </li>
        ))}
      </ol>
      {f.truncated && (
        <p className="text-xs text-slate-500">
          Showing the {f.parts.length} works closest to this one; the franchise has {f.size}.
        </p>
      )}
    </section>
  );
}
