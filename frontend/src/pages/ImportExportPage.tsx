import { ExportCard } from "@/features/portability/ExportCard";
import { ImportWizard } from "@/features/portability/ImportWizard";

export function ImportExportPage() {
  return (
    <section className="space-y-6">
      <h2 className="text-xl font-semibold">Import / export</h2>
      <ExportCard />
      <ImportWizard />
    </section>
  );
}
