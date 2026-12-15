import { useState } from "react";
import { mediaType } from "@/config/mediaTypes";
import { AddToLibrary } from "./AddToLibrary";
import type { SearchResult } from "./api";

function Cover({ result }: { result: SearchResult }) {
  const [failed, setFailed] = useState(false);
  if (result.cover_url && !failed) {
    return (
      <img
        src={result.cover_url}
        alt={`Cover of ${result.title}`}
        loading="lazy"
        onError={() => setFailed(true)}
        className="h-36 w-24 shrink-0 rounded-md object-cover"
      />
    );
  }
  return (
    <div
      data-testid="cover-fallback"
      aria-hidden="true"
      className="flex h-36 w-24 shrink-0 items-center justify-center rounded-md bg-slate-200 text-2xl font-semibold text-slate-500 dark:bg-slate-800"
    >
      {result.title.charAt(0).toUpperCase()}
    </div>
  );
}

export function ResultCard({ result }: { result: SearchResult }) {
  const meta = [mediaType(result.media_type).label, result.year, result.format?.replace(/_/g, " ")]
    .filter((x) => x != null && x !== "")
    .join(" · ");
  return (
    <li className="flex gap-3 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
      <Cover result={result} />
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div>
          <h3 className="font-semibold leading-snug">{result.title}</h3>
          <p className="text-sm text-slate-500 dark:text-slate-400">{meta}</p>
          {result.media_type === "book" && result.authors && result.authors.length > 0 && (
            <p data-testid="result-authors" className="text-sm text-slate-600 dark:text-slate-300">
              by {result.authors.join(", ")}
            </p>
          )}
        </div>
        {result.description && (
          <p className="line-clamp-3 text-sm text-slate-600 dark:text-slate-300">{result.description}</p>
        )}
        <ul aria-label="Sources" className="flex flex-wrap gap-1">
          {result.sources.map((s) => (
            <li key={`${s.provider}:${s.external_id}`}>
              {s.url ? (
                <a
                  href={s.url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700 hover:underline dark:bg-slate-800 dark:text-slate-300"
                >
                  {s.provider}
                </a>
              ) : (
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  {s.provider}
                </span>
              )}
            </li>
          ))}
        </ul>
        <div className="mt-auto">
          <AddToLibrary result={result} />
        </div>
      </div>
    </li>
  );
}
