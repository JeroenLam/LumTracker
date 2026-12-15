import { errorMessage } from "@/api/client";
import { Spinner } from "@/components/Spinner";
import { mediaTypesOfModule } from "@/modules/registry";
import { useModules } from "@/modules/useModules";
import { useSetHiddenModules } from "./api";

/** Settings > General > Modules: hide the sub-applications you do not use (saved at once). */
export function ModulesSection() {
  const { modules, enabledModules, isPending } = useModules();
  const set = useSetHiddenModules();
  const toggle = (id: string, show: boolean) => {
    const hidden = modules.filter((m) => !m.enabled && m.id !== id).map((m) => m.id);
    set.mutate(show ? hidden : [...hidden, id]);
  };

  return (
    <section aria-labelledby="modules-heading" className="space-y-3">
      <h2 id="modules-heading" className="text-xl font-semibold">
        Modules
      </h2>
      <p className="max-w-prose text-sm text-slate-600 dark:text-slate-400">
        Hide the parts of LumTracker you do not use. A hidden module disappears from the menu and its links open the
        first module that is left. Your data is kept. This only affects you.
      </p>
      {isPending && <Spinner label="Loading modules" />}
      <ul className="space-y-2">
        {modules.map((m) => {
          const only = m.enabled && enabledModules.length === 1;
          const types = mediaTypesOfModule(m.id).map((t) => t.label.toLowerCase());
          return (
            <li key={m.id}>
              <label className="flex min-h-11 items-center gap-3 text-sm md:min-h-0">
                <input
                  type="checkbox"
                  checked={m.enabled}
                  disabled={only || set.isPending}
                  onChange={(e) => toggle(m.id, e.target.checked)}
                  className="size-4"
                />
                <span>
                  <span className="font-medium">{m.label}</span>
                  <span className="ml-2 text-slate-600 dark:text-slate-400">
                    {types.length > 0 ? types.join(", ") : "board games"}
                  </span>
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      {enabledModules.length === 1 && (
        <p className="text-sm text-slate-600 dark:text-slate-400">At least one module has to stay visible.</p>
      )}
      {set.isError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          Could not save: {errorMessage(set.error)}
        </p>
      )}
    </section>
  );
}
