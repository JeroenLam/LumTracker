import { StatsView } from "@/features/stats/StatsView";
import { PageTitle } from "@/components/PageTitle";

export function StatsPage() {
  return (
    <section>
      <PageTitle>Stats</PageTitle>
      <StatsView />
    </section>
  );
}
