import { LibraryView } from "@/features/library/LibraryView";
import { PageTitle } from "@/components/PageTitle";

export function LibraryPage() {
  return (
    <section>
      <PageTitle>Library</PageTitle>
      <LibraryView />
    </section>
  );
}
