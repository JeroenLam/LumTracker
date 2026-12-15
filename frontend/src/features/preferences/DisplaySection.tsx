import { errorMessage } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { useDebugMode } from "@/debug/useDebugMode";
import { describeEnvironment } from "@/ui/detect";
import { SCALES, type UiScale } from "@/ui/scale";
import { useUiScale } from "@/ui/useUiScale";
import { useUiMode } from "@/ui/useUiMode";
import type { UiModeSetting } from "@/ui/prefs";
import { usePreferences, useSetTitleLanguage, useSetUiMode, type TitleLanguage } from "./api";

const OPTIONS: { value: TitleLanguage; label: string }[] = [
  { value: "english", label: "English" },
  { value: "romaji", label: "Romaji" },
  { value: "native", label: "Native" },
  { value: "default", label: "Provider default" },
];

const UI_OPTIONS: { value: UiModeSetting; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "mobile", label: "Mobile" },
  { value: "desktop", label: "Desktop" },
];

/** Settings > Display: which title of a work is shown everywhere (saved at once). */
export function DisplaySection() {
  const prefs = usePreferences();
  const set = useSetTitleLanguage();
  const setUi = useSetUiMode();
  const { setting, detected } = useUiMode();
  const [debug, setDebug] = useDebugMode();
  const [scale, setScale] = useUiScale();

  return (
    <section aria-labelledby="display-heading" className="space-y-3">
      <h2 id="display-heading" className="text-xl font-semibold">
        Display
      </h2>
      {prefs.isPending && <Spinner label="Loading preferences" />}
      {prefs.isError && <ErrorMessage error={prefs.error} />}
      {prefs.data && (
        <div className="space-y-1">
          <label htmlFor="title-language" className="block text-sm font-medium">
            Title language
          </label>
          <select
            id="title-language"
            aria-describedby="title-language-help"
            value={prefs.data.title_language}
            onChange={(e) => set.mutate(e.target.value as TitleLanguage)}
            className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
          >
            {OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <p id="title-language-help" className="text-sm text-slate-600 dark:text-slate-400">
            English falls back to the romaji title, then to the title the source
            gave. Romaji and Native fall back to that source title when a work
            has none. This only affects you.
          </p>
          {set.isError && (
            <p role="alert" className="text-sm text-red-700 dark:text-red-300">
              Could not save: {errorMessage(set.error)}
            </p>
          )}
        </div>
      )}
      {prefs.data && (
        <div className="space-y-1">
          <label htmlFor="ui-mode" className="block text-sm font-medium">
            Layout
          </label>
          <select
            id="ui-mode"
            aria-describedby="ui-mode-help"
            value={setting}
            onChange={(e) => setUi.mutate(e.target.value as UiModeSetting)}
            className="min-h-11 rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm md:min-h-0 dark:border-slate-700 dark:bg-slate-900"
          >
            {UI_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <p id="ui-mode-help" className="text-sm text-slate-600 dark:text-slate-400">
            Auto uses the mobile layout on narrow windows and on touch-first
            phones (right now: {detected}). Tablets and foldables get the desktop
            layout. Mobile and Desktop force one layout. This only affects you.
          </p>
          {debug && (
            <p className="text-xs text-slate-500 dark:text-slate-400">
              This browser reports: {describeEnvironment()}.
            </p>
          )}
          {setUi.isError && (
            <p role="alert" className="text-sm text-red-700 dark:text-red-300">
              Could not save: {errorMessage(setUi.error)}
            </p>
          )}
        </div>
      )}
      <div className="space-y-1">
        <label htmlFor="ui-scale" className="block text-sm font-medium">
          UI scale
        </label>
        <select
          id="ui-scale"
          aria-describedby="ui-scale-help"
          value={scale}
          onChange={(e) => setScale(Number(e.target.value) as UiScale)}
          className="min-h-11 rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm md:min-h-0 dark:border-slate-700 dark:bg-slate-900"
        >
          {SCALES.map((s) => (
            <option key={s} value={s}>
              {s}%{s === 100 ? " (default)" : ""}
            </option>
          ))}
        </select>
        <p id="ui-scale-help" className="text-sm text-slate-600 dark:text-slate-400">
          Makes the whole interface larger or smaller, in this browser only. Use it when everything
          looks too small, for example on a phone that shows pages zoomed out. It applies at once
          and is remembered.
        </p>
      </div>
      <div className="space-y-1">
        <label className="flex min-h-11 items-center gap-2 text-sm font-medium md:min-h-0">
          <input
            type="checkbox"
            checked={debug}
            onChange={(e) => setDebug(e.target.checked)}
            aria-describedby="debug-help"
            className="size-4"
          />
          Debug mode
        </label>
        <p id="debug-help" className="text-sm text-slate-600 dark:text-slate-400">
          Shows a small panel with the app version, the layout in use and what this browser reports
          (page and screen size, pixel ratio, touch, installed app, user agent), with a Copy button for
          bug reports. It is saved in this browser only.
        </p>
      </div>
    </section>
  );
}
