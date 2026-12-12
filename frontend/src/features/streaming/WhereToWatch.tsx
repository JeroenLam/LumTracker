import { errorMessage } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import {
  useSetWatchRegion,
  useWatch,
  type Watch,
  type WatchProvider,
} from "./api";
import { RegionSelect } from "./RegionSelect";

const GROUPS: {
  key: "flatrate" | "free" | "ads" | "rent" | "buy";
  label: string;
}[] = [
  { key: "flatrate", label: "Stream" },
  { key: "free", label: "Free" },
  { key: "ads", label: "Ads" },
  { key: "rent", label: "Rent" },
  { key: "buy", label: "Buy" },
];

/** Streaming data comes from TMDB's JustWatch feed, which requires this credit. */
const FALLBACK_ATTRIBUTION = "Streaming data provided by JustWatch";

function Chip({ provider }: { provider: WatchProvider }) {
  return (
    <li
      title={provider.name}
      className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white p-1 text-xs dark:border-slate-700 dark:bg-slate-900"
    >
      {provider.logo_url ? (
        <img
          src={provider.logo_url}
          alt={provider.name}
          loading="lazy"
          className="size-8 rounded-md"
        />
      ) : (
        <span className="px-1.5 py-1">{provider.name}</span>
      )}
    </li>
  );
}

function Groups({ watch }: { watch: Watch }) {
  const shown = GROUPS.filter((g) => watch[g.key].length > 0);
  return (
    <dl className="space-y-2">
      {shown.map((g) => (
        <div
          key={g.key}
          className="flex flex-wrap items-center gap-x-3 gap-y-1"
        >
          <dt className="w-14 shrink-0 text-xs font-medium uppercase tracking-wide text-slate-500">
            {g.label}
          </dt>
          <dd>
            <ul aria-label={g.label} className="flex flex-wrap gap-1.5">
              {watch[g.key].map((p) => (
                <Chip key={p.id} provider={p} />
              ))}
            </ul>
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * "Where to watch" on the media page. The caller renders it only for works with a TMDB id.
 * Without a saved region it asks for one (and saves it as the preference).
 */
export function WhereToWatch({ mediaId }: { mediaId: number }) {
  const watch = useWatch(mediaId);
  const setRegion = useSetWatchRegion();
  const data = watch.data;
  const empty =
    data !== undefined && GROUPS.every((g) => data[g.key].length === 0);

  return (
    <section aria-labelledby="watch-heading" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="watch-heading" className="text-lg font-semibold">
          Where to watch
        </h2>
        {data?.region && (
          <RegionSelect
            id="watch-region"
            label="Region"
            value={data.region}
            disabled={setRegion.isPending}
            onChange={(r) => setRegion.mutate(r)}
          />
        )}
      </div>

      {watch.isPending && <Spinner label="Loading streaming availability" />}
      {watch.isError && <ErrorMessage error={watch.error} />}
      {setRegion.isError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          Could not save the region: {errorMessage(setRegion.error)}
        </p>
      )}

      {data && data.region === null && data.reason === "region not set" && (
        <div className="space-y-1">
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Choose your country to see where this is available.
          </p>
          <RegionSelect
            id="watch-region-pick"
            label="Region"
            value={null}
            disabled={setRegion.isPending}
            onChange={(r) => setRegion.mutate(r)}
          />
        </div>
      )}

      {data && data.region !== null && data.reason && (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Streaming availability is not available: {data.reason}.
        </p>
      )}

      {data && data.region !== null && !data.reason && empty && (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Not available to stream, rent or buy in this region.
        </p>
      )}

      {data && !data.reason && !empty && <Groups watch={data} />}

      {data && !data.reason && data.link && (
        <a
          href={data.link}
          target="_blank"
          rel="noreferrer"
          className="inline-block text-sm text-brand-600 underline dark:text-brand-500"
        >
          More options
        </a>
      )}

      <p className="text-xs text-slate-500">
        {data?.attribution ?? FALLBACK_ATTRIBUTION}
      </p>
    </section>
  );
}
