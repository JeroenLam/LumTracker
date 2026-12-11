import { ExportCard } from "@/features/portability/ExportCard";
import { ImportWizard } from "@/features/portability/ImportWizard";

export function ImportExportPage() {
  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-semibold">Import / export</h1>
      <ExportCard />
      <ImportWizard />
    </section>
  );
}
