import { Link, useParams } from "react-router-dom";
import { ApiError } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { mediaType } from "@/config/mediaTypes";
import { statusLabel } from "@/features/library/statuses";
import { latestChapter } from "@/features/library/release";
import { useEntryDetail, useMedia, type MediaDetail } from "./api";
import { MediaIntegrations } from "@/features/integrations/MediaIntegrations";
import { GroupsPanel } from "@/features/groups/GroupsPanel";
import { FranchisePanel } from "@/features/franchise/FranchisePanel";
import { SimilarWorks } from "@/features/discover/SimilarWorks";
import { WhereToWatch } from "@/features/streaming/WhereToWatch";
import { hasTmdbId } from "@/features/streaming/hasTmdbId";
import { LibraryPanel } from "./LibraryPanel";
import { RefreshNowButton } from "./RefreshNowButton";
import { UnitList } from "./UnitList";

const label = (s: string) => s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

export function MediaPage() {
  const id = Number(useParams().id);
  const media = useMedia(id);

  const notFound = (
    <div className="space-y-2 p-6 text-center">
      <h1 className="text-2xl font-semibold">Not found</h1>
      <p className="text-slate-500">This item does not exist in LumTracker.</p>
      <Link to="/library" className="text-brand-600 underline">
        Back to library
      </Link>
    </div>
  );
  if (Number.isNaN(id) || id <= 0) return notFound;
  if (media.isPending) return <Spinner label="Loading" />;
  if (media.isError) {
    return media.error instanceof ApiError && media.error.status === 404 ? notFound : <ErrorMessage error={media.error} />;
  }
  return <Detail media={media.data} />;
}

function Detail({ media }: { media: MediaDetail }) {
  const entry = useEntryDetail(media.library_entry_id);
  const completed = new Set(entry.data?.completed_unit_ids ?? []);
  const seasonScores = new Map((entry.data?.season_scores ?? []).map((s) => [s.season_number, s.score]));
  const cover = media.images.find((i) => i.kind === "cover" || i.kind === "poster");
  const banner = media.images.find((i) => i.kind === "banner" || i.kind === "backdrop");
  const aliases = [...new Set([media.original_title, ...media.titles.map((t) => t.title)])].filter(
    (t) => t !== media.title,
  );
  const credits = Object.entries(
    media.credits.reduce<Record<string, string[]>>((acc, c) => {
      (acc[c.role] ??= []).push(c.name);
      return acc;
    }, {}),
  );
  const facts: [string, string | null][] = [
    ["Type", mediaType(media.media_type).label],
    ["Format", media.format ? label(media.format) : null],
    ["Status", label(media.release_status)],
    [
      "Season",
      media.season ? `${label(media.season.toLowerCase())}${media.season_year ? ` ${media.season_year}` : ""}` : null,
    ],
    ["Start", media.start_date],
    ["End", media.end_date],
    ["Units", media.unit_count ? String(media.unit_count) : null],
    ["Latest chapter", latestChapter(media)?.detail ?? null],
    ["Volumes", media.volume_count ? String(media.volume_count) : null],
    ["Average score", media.average_score !== null ? String(media.average_score) : null],
  ];

  return (
    <article className="space-y-6">
      {banner && (
        <img src={banner.url} alt="" className="h-32 w-full rounded-lg object-cover sm:h-48" />
      )}
      <header className="flex flex-col gap-4 sm:flex-row">
        {cover ? (
          <img src={cover.url} alt={`Cover of ${media.title}`} className="w-40 shrink-0 self-start rounded-lg object-cover" />
        ) : (
          <div
            aria-hidden="true"
            className="flex h-56 w-40 shrink-0 items-center justify-center rounded-lg bg-slate-200 text-4xl text-slate-400 dark:bg-slate-800"
          >
            {media.title.charAt(0).toUpperCase()}
          </div>
        )}
        <div className="min-w-0 space-y-3">
          <h1 className="text-2xl font-bold">{media.title}</h1>
          {entry.data && (
            <p className="text-sm text-slate-500">In your library: {statusLabel(entry.data.status)}</p>
          )}
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            {facts
              .filter((f): f is [string, string] => f[1] !== null)
              .map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-slate-500">{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
          </dl>
          <RefreshNowButton mediaId={media.id} />
        </div>
      </header>

      {(media.genres.length > 0 || media.tags.length > 0) && (
        <section aria-labelledby="tags-heading" className="space-y-2">
          <h2 id="tags-heading" className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Genres and tags
          </h2>
          <ul className="flex flex-wrap gap-1.5 text-xs">
            {media.genres.map((g) => (
              <li key={`g-${g}`} className="rounded-full bg-brand-100 px-2 py-0.5 text-brand-800 dark:bg-slate-800 dark:text-slate-200">
                {g}
              </li>
            ))}
            {media.tags.map((t) => (
              <li key={`t-${t.name}`} className="rounded-full border border-slate-300 px-2 py-0.5 dark:border-slate-700">
                {t.name}
              </li>
            ))}
          </ul>
        </section>
      )}

      <LibraryPanel media={media} entry={entry} />
      <MediaIntegrations mediaId={media.id} />

      <GroupsPanel mediaId={media.id} entryId={media.library_entry_id} />

      {(media.units.length > 0 || !!media.unit_count) && (
        <UnitList media={media} entryId={media.library_entry_id} completedIds={completed} seasonScores={seasonScores} />
      )}

      {hasTmdbId(media) && <WhereToWatch mediaId={media.id} />}

      {media.description && (
        <section aria-labelledby="desc-heading" className="space-y-1">
          <h2 id="desc-heading" className="text-lg font-semibold">
            Description
          </h2>
          <p className="whitespace-pre-line text-sm leading-relaxed">{media.description}</p>
        </section>
      )}

      {aliases.length > 0 && (
        <section aria-labelledby="aka-heading" className="space-y-1">
          <h2 id="aka-heading" className="text-lg font-semibold">
            Also known as
          </h2>
          <ul aria-label="Alternative titles" className="space-y-0.5 text-sm text-slate-600 dark:text-slate-400">
            {aliases.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        </section>
      )}

      {credits.length > 0 && (
        <section aria-labelledby="credits-heading" className="space-y-1">
          <h2 id="credits-heading" className="text-lg font-semibold">
            Credits
          </h2>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            {credits.map(([role, names]) => (
              <div key={role} className="contents">
                <dt className="text-slate-500">{label(role)}</dt>
                <dd>{names.join(", ")}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {media.external_ids.length > 0 && (
        <section aria-labelledby="src-heading" className="space-y-1">
          <h2 id="src-heading" className="text-lg font-semibold">
            Sources
          </h2>
          <ul className="space-y-1 text-sm">
            {media.external_ids.map((x) => (
              <li key={`${x.provider}-${x.external_id}`}>
                {x.url ? (
                  <a href={x.url} target="_blank" rel="noreferrer" className="text-brand-600 underline dark:text-brand-500">
                    {x.provider}
                  </a>
                ) : (
                  x.provider
                )}{" "}
                <span className="text-slate-500">{x.external_id}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <FranchisePanel mediaId={media.id} />

      <SimilarWorks mediaId={media.id} />

      {media.relations.length > 0 && (
        <section aria-labelledby="rel-heading" className="space-y-1">
          <h2 id="rel-heading" className="text-lg font-semibold">
            Related
          </h2>
          <ul className="space-y-1 text-sm">
            {media.relations.map((r) => (
              <li key={`${r.relation_type}-${r.media.id}`}>
                <span className="mr-2 text-slate-500">{label(r.relation_type)}</span>
                <Link to={`/media/${r.media.id}`} className="text-brand-600 underline dark:text-brand-500">
                  {r.media.title}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
