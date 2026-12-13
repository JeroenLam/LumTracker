import { HomeView } from "@/features/home/HomeView";
import { PageTitle } from "@/components/PageTitle";

export function HomePage() {
  return (
    <section>
      <PageTitle>Home</PageTitle>
      <HomeView />
    </section>
  );
}
