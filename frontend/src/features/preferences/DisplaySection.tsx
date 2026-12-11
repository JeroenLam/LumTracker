import { errorMessage } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { usePreferences, useSetTitleLanguage, type TitleLanguage } from "./api";

const OPTIONS: { value: TitleLanguage; label: string }[] = [
  { value: "english", label: "English" },
  { value: "romaji", label: "Romaji" },
  { value: "native", label: "Native" },
  { value: "default", label: "Provider default" },
];

/** Settings > Display: which title of a work is shown everywhere (saved at once). */
export function DisplaySection() {
  const prefs = usePreferences();
  const set = useSetTitleLanguage();

  return (
    <section aria-labelledby="display-heading" className="space-y-3">
      <h2 id="display-heading" className="text-xl font-semibold">
        Display
      </h2>
      {prefs.isPending && <Spinner label="Loading preferences" />}
      {prefs.isError && <ErrorMessage error={prefs.error} />}
      {prefs.data && (
        <div className="space-y-1">
          <label htmlFor="title-language" className="block text-sm font-medium">
            Title language
          </label>
          <select
            id="title-language"
            aria-describedby="title-language-help"
            value={prefs.data.title_language}
            onChange={(e) => set.mutate(e.target.value as TitleLanguage)}
            className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
          >
            {OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <p id="title-language-help" className="text-sm text-slate-600 dark:text-slate-400">
            English falls back to the romaji title, then to the title the source
            gave. Romaji and Native fall back to that source title when a work
            has none. This only affects you.
          </p>
          {set.isError && (
            <p role="alert" className="text-sm text-red-700 dark:text-red-300">
              Could not save: {errorMessage(set.error)}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
