import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { FormSheet } from "@/components/FormSheet";
import { useModulePath } from "@/modules/useCurrentModule";
import { ManualBookForm } from "./ManualBookForm";

/** What the book page shows once: passed in the navigation state after a book is added. */
export interface BookFlash {
  message: string;
  warnings: string[];
}

/**
 * The search page's "Can't find it?" action on book searches. Opens the manual book form,
 * prefilled with the search text; on success it opens the new book's page with a confirmation.
 */
export function CantFindBook({ query }: { query: string }) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const mp = useModulePath();
  return (
    <section
      aria-label="Can't find it?"
      className="rounded-lg border border-dashed border-slate-300 p-4 text-sm dark:border-slate-700"
    >
      <p className="font-medium">Can&rsquo;t find it?</p>
      <p className="mt-1 text-slate-600 dark:text-slate-400">
        A book that no provider knows can still be tracked: add it by hand.
      </p>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(true)}
        className="mt-2 inline-flex min-h-11 items-center rounded-md border border-slate-300 px-4 font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
      >
        Add a book manually
      </button>
      {open && (
        <div className="mt-3">
          <FormSheet title="Add a book manually" onClose={() => setOpen(false)}>
            <ManualBookForm
              initialTitle={query}
              onCancel={() => setOpen(false)}
              onCreated={(id, warnings) =>
                navigate(mp(`/media/${id}`), {
                  state: {
                    flash: { message: "Book added. Add it to your library to track its pages.", warnings },
                  },
                })
              }
            />
          </FormSheet>
        </div>
      )}
    </section>
  );
}
