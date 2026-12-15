import { writeStartPage, useStartPage, type StartPage } from "@/modules/startPage";
import { useModules } from "@/modules/useModules";

const OPTIONS: { value: StartPage; label: string; help: string }[] = [
  { value: "last", label: "Last module", help: "Opens the module you used last (the home of Watch, Read or Games)." },
  { value: "hub", label: "Hub", help: "Opens a page with one card per module: counts and what is in progress." },
];

/**
 * Settings > General > Start page: where `/` opens. Only offered with more than one module
 * visible, since with one there is nothing to choose. Remembered in this browser.
 */
export function StartPageSection() {
  const { enabledModules } = useModules();
  const start = useStartPage();
  const several = enabledModules.length > 1;
  return (
    <section aria-labelledby="start-page-heading" className="space-y-3">
      <h2 id="start-page-heading" className="text-xl font-semibold">
        Start page
      </h2>
      {!several ? (
        <p className="max-w-prose text-sm text-slate-600 dark:text-slate-400">
          With one module visible the start page is that module&apos;s home. Show another module to choose the hub.
        </p>
      ) : (
        <fieldset className="space-y-2">
          <legend className="sr-only">Start page</legend>
          {OPTIONS.map((o) => (
            <label key={o.value} className="flex min-h-11 items-start gap-3 text-sm md:min-h-0">
              <input
                type="radio"
                name="start-page"
                value={o.value}
                checked={start === o.value}
                onChange={() => writeStartPage(o.value)}
                className="mt-1 size-4"
              />
              <span>
                <span className="block font-medium">{o.label}</span>
                <span className="block text-slate-600 dark:text-slate-400">{o.help}</span>
              </span>
            </label>
          ))}
        </fieldset>
      )}
    </section>
  );
}
