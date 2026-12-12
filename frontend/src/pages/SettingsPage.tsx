import { Link } from "react-router-dom";
import { useAuthStatus } from "@/auth/useAuth";
import { DisplaySection } from "@/features/preferences/DisplaySection";
import { StreamingSection } from "@/features/streaming/StreamingSection";
import { SourcesSection } from "@/features/sources/SourcesSection";

/** User settings. Sections are added here as they appear; admin tools live under it. */
export function SettingsPage() {
  const auth = useAuthStatus();
  return (
    <div className="space-y-8">
      <h1 className="text-2xl font-semibold">Settings</h1>
      <DisplaySection />
      <StreamingSection />
      <SourcesSection />
      {auth.data?.user?.is_admin && (
        <p className="text-sm">
          Administrator:{" "}
          <Link className="underline" to="/settings/integrations">
            manage integrations
          </Link>
        </p>
      )}
    </div>
  );
}
