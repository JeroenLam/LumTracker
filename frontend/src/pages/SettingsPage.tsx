import { Navigate, useLocation } from "react-router-dom";
import { DisplaySection } from "@/features/preferences/DisplaySection";
import { ModulesSection } from "@/features/preferences/ModulesSection";
import { StartPageSection } from "@/features/preferences/StartPageSection";
import { StreamingSection } from "@/features/streaming/StreamingSection";

/** Settings > General: per-user display, module and start page preferences, and streaming. */
export function SettingsPage() {
  const { hash, search } = useLocation();
  // Sources used to be a section of this page; its old anchor now opens the Sources tab.
  if (hash === "#sources" || hash === "#sources-heading") {
    return <Navigate to={{ pathname: "/settings/sources", search }} replace />;
  }
  return (
    <div className="space-y-8">
      <DisplaySection />
      <ModulesSection />
      <StartPageSection />
      <StreamingSection />
    </div>
  );
}
