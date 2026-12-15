import { RefreshSourceDataCard } from "@/features/refresh/RefreshSourceDataCard";
import { SourcesSection } from "@/features/sources/SourcesSection";

/** Settings > Sources: per-user source switches grouped by media type, and the source data refresh. */
export function SourcesPage() {
  return (
    <div className="space-y-8">
      <SourcesSection />
      <RefreshSourceDataCard />
    </div>
  );
}
