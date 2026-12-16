import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { errorMessage } from "@/api/client";
import { mediaType } from "@/config/mediaTypes";
import type { Schema } from "@/api/client";
import { useSetSource, useSources, useTestSource, type Source } from "./api";

type MediaTypeId = Schema["MediaType"];

/** The Sources tab's groups, in display order. A source shows under each type it serves. */
const SOURCE_GROUPS: readonly MediaTypeId[] = ["anime", "movie", "series", "manga", "book"];

const btn =
  "rounded-md border border-slate-300 px-2.5 py-1 text-sm hover:bg-slate-100 disabled:opacity-60 dark:border-slate-700 dark:hover:bg-slate-800";

function Switch({
  checked,
  label,
  disabled,
  onChange,
}: {
  checked: boolean;
  label: string;
  disabled?: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors disabled:opacity-50 ${
        checked ? "bg-brand-600" : "bg-slate-300 dark:bg-slate-700"
      }`}
    >
      <span
        aria-hidden="true"
        className={`inline-block h-5 w-5 rounded-full bg-white shadow transition-transform ${
          checked ? "translate-x-5" : "translate-x-0.5"
        }`}
      />
    </button>
  );
}

function statusText(s: Source): string {
  if (!s.globally_enabled)
    return s.disabled_reason ?? "Turned off by the server";
  return s.user_enabled ? "On" : "Off for you";
}

function SourceRow({
  source,
  onToggle,
  toggleError,
}: {
  source: Source;
  onToggle: (enabled: boolean) => void;
  toggleError: unknown;
}) {
  const test = useTestSource();
  const result = test.data;
  return (
    <li className="space-y-2 rounded-lg border border-slate-200 p-4 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <h4 className="font-medium">{source.display_name}</h4>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            {source.media_types.length > 0 ? source.media_types.join(", ") : "Computer games"}
            {source.discovery.length > 0 && " · discovery"}
          </p>
        </div>
        <span
          className={`rounded px-1.5 py-0.5 text-xs font-medium ${
            source.effective_enabled
              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
              : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
          }`}
        >
          {statusText(source)}
        </span>
        <Switch
          checked={source.user_enabled && source.globally_enabled}
          label={`Use ${source.display_name}`}
          disabled={!source.globally_enabled}
          onChange={onToggle}
        />
        <button
          type="button"
          className={btn}
          disabled={!source.globally_enabled || test.isPending}
          aria-label={`Test ${source.display_name}`}
          onClick={() => test.mutate(source.name)}
        >
          {test.isPending ? "Testing…" : "Test"}
        </button>
      </div>
      <div aria-live="polite" className="text-sm">
        {test.isError && (
          <p className="text-red-700 dark:text-red-300">
            Test failed: {errorMessage(test.error)}
          </p>
        )}
        {result?.ok && (
          <p className="text-emerald-700 dark:text-emerald-400">
            Reachable: answered in {result.latency_ms} ms
            {result.media_type !== null && ` (${result.media_type} search)`}
          </p>
        )}
        {result && !result.ok && (
          <p className="text-red-700 dark:text-red-300">
            Not working: {result.error} (after {result.latency_ms} ms)
          </p>
        )}
      </div>
      {toggleError != null && <ErrorMessage error={toggleError} />}
    </li>
  );
}

/**
 * Settings > Sources: per-user on/off for every metadata provider, grouped by media type, plus a
 * connection test. The switch state is one per source (the list is keyed by provider name), so a
 * source shared by two groups shows the same state in both.
 */
export function SourcesSection() {
  const sources = useSources();
  const set = useSetSource();

  return (
    <section aria-labelledby="sources-heading" className="space-y-6">
      <div>
        <h2 id="sources-heading" className="text-xl font-semibold">
          Sources
        </h2>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Turn off a source to skip it in search and discovery. This only
          affects you. Use Test to see whether a source answers and why it
          fails.
        </p>
      </div>
      {sources.isPending && <Spinner label="Loading sources" />}
      {sources.isError && <ErrorMessage error={sources.error} />}
      {sources.data &&
        [
          ...SOURCE_GROUPS.map((type) => ({
            id: `sources-${type}`,
            label: mediaType(type).label,
            list: sources.data.filter((s) => s.media_types.includes(type)),
            key: type,
          })),
          // Sources that serve no media type (Steam) are for the Games module.
          {
            id: "sources-games",
            label: "Games",
            list: sources.data.filter((s) => s.media_types.length === 0),
            key: "games",
          },
        ].map((group) => {
          if (group.list.length === 0) return null;
          return (
            <section key={group.key} aria-labelledby={group.id} className="space-y-3">
              <h3 id={group.id} className="text-lg font-semibold">
                {group.label}
              </h3>
              <ul className="space-y-3">
                {group.list.map((s) => (
                  <SourceRow
                    key={`${group.key}:${s.name}`}
                    source={s}
                    toggleError={
                      set.isError && set.variables?.name === s.name ? set.error : null
                    }
                    onToggle={(enabled) => set.mutate({ name: s.name, enabled })}
                  />
                ))}
              </ul>
            </section>
          );
        })}
      {sources.data && sources.data.length === 0 && (
        <p className="text-sm text-slate-600 dark:text-slate-400">No sources are available.</p>
      )}
    </section>
  );
}
