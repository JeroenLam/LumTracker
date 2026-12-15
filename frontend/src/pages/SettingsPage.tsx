import { DisplaySection } from "@/features/preferences/DisplaySection";
import { ModulesSection } from "@/features/preferences/ModulesSection";
import { StreamingSection } from "@/features/streaming/StreamingSection";
import { SourcesSection } from "@/features/sources/SourcesSection";

/** Settings > General: per-user display, streaming and source preferences. */
export function SettingsPage() {
  return (
    <div className="space-y-8">
      <DisplaySection />
      <ModulesSection />
      <StreamingSection />
      <SourcesSection />
    </div>
  );
}
