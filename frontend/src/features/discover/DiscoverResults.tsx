import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { resultKey } from "@/features/search/api";
import { ProviderStrip } from "@/features/search/ProviderStrip";
import { ResultCard } from "@/features/search/ResultCard";
import { useDiscover, type DiscoverParams } from "./api";

/** One discovery list: provider status strip plus result cards with add-to-library. */
export function DiscoverResults({ params, label }: { params: DiscoverParams; label: string }) {
  const discover = useDiscover(params);

  if (discover.isPending) return <Spinner label="Loading suggestions" />;
  if (discover.isError) return <ErrorMessage error={discover.error} />;

  const { results, providers, because, message } = discover.data;
  return (
    <div className="flex flex-col gap-4">
      {because && (
        <p className="text-sm text-slate-600 dark:text-slate-300">
          Because you liked <strong>{because.title}</strong>
        </p>
      )}
      <ProviderStrip providers={providers} message={message} />
      {results.length === 0 ? (
        <p className="text-slate-500">Nothing new to suggest right now.</p>
      ) : (
        <ul aria-label={label} className="grid gap-3 md:grid-cols-2">
          {results.map((r) => (
            <ResultCard key={resultKey(r)} result={r} />
          ))}
        </ul>
      )}
    </div>
  );
}
