import { ReadHomeView } from "@/features/home/ReadHomeView";
import { PageTitle } from "@/components/PageTitle";

export function ReadHomePage() {
  return (
    <section>
      <PageTitle>Home</PageTitle>
      <ReadHomeView />
    </section>
  );
}
