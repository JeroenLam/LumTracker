import { useEffect, useState } from "react";
import type { BookFlash } from "./CantFindBook";

const SHOW_MS = 6000;

/** A short confirmation on the book page after adding a book; warnings (a cover not saved) stay listed. */
export function BookFlashToast({ flash }: { flash: BookFlash }) {
  const [shown, setShown] = useState(true);
  useEffect(() => {
    const timer = setTimeout(() => setShown(false), SHOW_MS);
    return () => clearTimeout(timer);
  }, []);
  if (!shown) return null;
  return (
    <div
      role="status"
      className="fixed inset-x-4 bottom-4 z-40 mx-auto max-w-md space-y-1 rounded-lg bg-slate-900 p-4 text-sm text-white shadow-lg sm:inset-x-auto sm:right-4 dark:bg-slate-100 dark:text-slate-900"
    >
      <div className="flex items-start gap-3">
        <p className="flex-1">{flash.message}</p>
        <button
          type="button"
          aria-label="Dismiss"
          onClick={() => setShown(false)}
          className="min-h-11 min-w-11 rounded-md px-2 hover:bg-slate-700 dark:hover:bg-slate-300"
        >
          ×
        </button>
      </div>
      {flash.warnings.map((w) => (
        <p key={w} className="text-amber-200 dark:text-amber-800">
          {w}
        </p>
      ))}
    </div>
  );
}
