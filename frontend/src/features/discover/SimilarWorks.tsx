import { resultKey } from "@/features/search/api";
import { ResultCard } from "@/features/search/ResultCard";
import { useDiscover } from "./api";

export const SIMILAR_LIMIT = 6;

/**
 * "Similar works" on the media page: provider recommendations for this work that the user does
 * not track yet. Hidden while loading, on failure and when there is nothing to suggest, so it
 * never gets in the way of the page.
 */
export function SimilarWorks({ mediaId }: { mediaId: number }) {
  const similar = useDiscover({ kind: "because", mediaId, limit: SIMILAR_LIMIT });
  const results = similar.data?.results ?? [];
  if (results.length === 0) return null;
  return (
    <section aria-labelledby="similar-heading" className="space-y-2">
      <h2 id="similar-heading" className="text-lg font-semibold">
        Similar works
      </h2>
      <ul aria-label="Similar works" className="grid gap-3 md:grid-cols-2">
        {results.map((r) => (
          <ResultCard key={resultKey(r)} result={r} />
        ))}
      </ul>
    </section>
  );
}
