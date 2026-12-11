import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { resultKey, useSearch } from "./api";
import { ProviderStrip } from "./ProviderStrip";
import { ResultCard } from "./ResultCard";

export function SearchResults({ q, type }: { q: string; type: string | null }) {
  const search = useSearch(q, type);

  if (!q) {
    return <p className="text-slate-500">Type a title to search all your sources.</p>;
  }
  if (search.isPending) return <Spinner label="Searching" />;
  if (search.isError) return <ErrorMessage error={search.error} />;

  const { results, providers, message } = search.data;
  return (
    <div className="flex flex-col gap-4">
      <ProviderStrip providers={providers} message={message} />
      {results.length === 0 ? (
        <p className="text-slate-500">No results for &ldquo;{q}&rdquo;.</p>
      ) : (
        <ul aria-label="Search results" className="grid gap-3 md:grid-cols-2">
          {results.map((r) => (
            <ResultCard key={resultKey(r)} result={r} />
          ))}
        </ul>
      )}
    </div>
  );
}
