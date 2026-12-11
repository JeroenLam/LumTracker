import { useId, useState } from "react";
import { errorMessage } from "@/api/client";
import { STATUS_OPTIONS, useAddToLibrary, type LibraryStatus, type SearchResult } from "./api";

/** Status picker + add button, or an "In library" badge when the work is already tracked. */
export function AddToLibrary({ result }: { result: SearchResult }) {
  const [status, setStatus] = useState<LibraryStatus>("planning");
  const add = useAddToLibrary(result);
  const id = useId();

  if (result.in_library) {
    return (
      <span className="inline-flex items-center rounded-md bg-emerald-100 px-2.5 py-1 text-sm font-medium text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
        In library
      </span>
    );
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={id} className="sr-only">
          Status for {result.title}
        </label>
        <select
          id={id}
          value={status}
          onChange={(e) => setStatus(e.target.value as LibraryStatus)}
          className="rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900"
        >
          {STATUS_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          disabled={add.isPending}
          onClick={() => add.mutate(status)}
          aria-label={`Add ${result.title} to library`}
          className="rounded-md bg-brand-600 px-3 py-1 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
        >
          {add.isPending ? "Adding..." : "Add"}
        </button>
      </div>
      {add.isError && (
        <p role="alert" className="mt-1 text-sm text-red-700 dark:text-red-300">
          {errorMessage(add.error, "Could not add this to your library")}
        </p>
      )}
    </div>
  );
}
