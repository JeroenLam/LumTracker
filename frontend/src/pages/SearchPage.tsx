import { useEffect, useState } from "react";
import { PageTitle } from "@/components/PageTitle";
import { useSearchParams } from "react-router-dom";
import { CantFindBook } from "@/features/media/CantFindBook";
import { CantFindSeries } from "@/features/media/CantFindSeries";
import { MediaTypeTabs } from "@/features/search/MediaTypeTabs";
import { SearchResults } from "@/features/search/SearchResults";
import { useDebouncedValue } from "@/features/search/useDebouncedValue";
import { mediaTypesOfModule } from "@/modules/registry";
import { useCurrentModule } from "@/modules/useCurrentModule";

export const SEARCH_DEBOUNCE_MS = 300;

/** Search box and media-type tabs; the query and tab live in the URL (`?q=&type=`). */
export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const module = useCurrentModule();
  const labels = mediaTypesOfModule(module.id).map((t) => t.label.toLowerCase());
  const what = labels.length > 1 ? `${labels.slice(0, -1).join(", ")} and ${labels.at(-1)}` : (labels[0] ?? "titles");
  const urlQuery = params.get("q") ?? "";
  const type = params.get("type");
  const [text, setText] = useState(urlQuery);
  const debounced = useDebouncedValue(text, SEARCH_DEBOUNCE_MS);

  const setQuery = (value: string) => {
    const q = value.trim();
    setParams(
      (prev) => {
        if ((prev.get("q") ?? "") === q) return prev;
        const next = new URLSearchParams(prev);
        if (q) next.set("q", q);
        else next.delete("q");
        return next;
      },
      { replace: true },
    );
  };

  // Push the debounced text into the URL (replace: typing should not flood history).
  useEffect(() => {
    setQuery(debounced);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only react to the debounced text
  }, [debounced]);

  const setType = (value: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value) next.set("type", value);
        else next.delete("type");
        return next;
      },
      { replace: true },
    );

  return (
    <section className="flex flex-col gap-4">
      <PageTitle>Search</PageTitle>
      <form role="search" onSubmit={(e) => {
          e.preventDefault();
          setQuery(text);
        }} className="flex flex-col gap-3">
        <label htmlFor="search-q" className="sr-only">
          Search for a title
        </label>
        <input
          id="search-q"
          type="search"
          autoFocus
          value={text}
          maxLength={200}
          onChange={(e) => {
            setText(e.target.value);
            if (!e.target.value.trim()) setQuery(""); // clearing needs no debounce
          }}
          placeholder={`Search ${what}`}
          className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
        />
        <MediaTypeTabs value={type} onChange={setType} />
      </form>
      <SearchResults q={urlQuery.trim()} type={type} />
      {module.id === "read" && urlQuery.trim() !== "" && (type === null || type === "book") && (
        <CantFindBook query={urlQuery.trim()} />
      )}
      {module.id === "watch" && urlQuery.trim() !== "" && (type === null || type === "anime" || type === "series") && (
        <CantFindSeries query={urlQuery.trim()} initialType={type === "series" ? "series" : "anime"} />
      )}
    </section>
  );
}
