import { useEffect, useState } from "react";

const DISMISSED_KEY = "lumtracker.installHint.dismissed";

interface InstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

/** Dismissible "Install LumTracker" hint, shown only when the browser offers installation. */
export function InstallHint() {
  const [event, setEvent] = useState<InstallPromptEvent | null>(null);
  const [dismissed, setDismissed] = useState(
    () => localStorage.getItem(DISMISSED_KEY) === "1",
  );

  useEffect(() => {
    const onPrompt = (e: Event) => {
      e.preventDefault(); // keep it for our own button
      setEvent(e as InstallPromptEvent);
    };
    const onInstalled = () => setEvent(null);
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", onInstalled);
    return () => {
      window.removeEventListener("beforeinstallprompt", onPrompt);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);

  if (!event || dismissed) return null;

  const dismiss = () => {
    localStorage.setItem(DISMISSED_KEY, "1");
    setDismissed(true);
  };
  const install = async () => {
    await event.prompt();
    await event.userChoice;
    setEvent(null); // the browser only allows one prompt per event
  };

  return (
    <div
      role="region"
      aria-label="Install app"
      className="flex items-center justify-center gap-3 bg-brand-50 px-4 py-2 text-sm text-brand-700 dark:bg-slate-800 dark:text-slate-100"
    >
      <span>Install LumTracker for quick access and offline use.</span>
      <button
        type="button"
        onClick={() => void install()}
        className="rounded-md bg-brand-600 px-2.5 py-1 font-medium text-white hover:bg-brand-700"
      >
        Install
      </button>
      <button type="button" onClick={dismiss} className="underline">
        Not now
      </button>
    </div>
  );
}
