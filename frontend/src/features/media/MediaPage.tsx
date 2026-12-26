import { Section } from "@/components/Section";
import { useIsMobile } from "@/ui/useUiMode";
import { Link, Navigate, useLocation, useParams } from "react-router-dom";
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
import { ManualSeriesEpisodes } from "./ManualSeriesEpisodes";
import { SeasonNamesEditor } from "./SeasonNamesEditor";
import { BookDetail } from "./BookDetail";
import { BookFlashToast } from "./BookFlashToast";
import type { BookFlash } from "./CantFindBook";
import { moduleOfMediaType } from "@/modules/registry";
import { useCurrentModule, useModulePath } from "@/modules/useCurrentModule";

const label = (s: string) => s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

export function MediaPage() {
  const mp = useModulePath();
  const id = Number(useParams().id);
  const media = useMedia(id);
  const module = useCurrentModule();
  const { search, hash, state } = useLocation();

  const notFound = (
    <div className="space-y-2 p-6 text-center">
      <h1 className="text-2xl font-semibold">Not found</h1>
      <p className="text-slate-500">This item does not exist in LumTracker.</p>
      <Link to={mp("/library")} className="text-brand-600 underline">
        Back to library
      </Link>
    </div>
  );
  if (Number.isNaN(id) || id <= 0) return notFound;
  if (media.isPending) return <Spinner label="Loading" />;
  if (media.isError) {
    return media.error instanceof ApiError && media.error.status === 404 ? notFound : <ErrorMessage error={media.error} />;
  }
  // A manga opened under /watch (or an anime under /read) belongs to the other module.
  const owner = moduleOfMediaType(media.data.media_type);
  if (owner && owner.id !== module.id) return <Navigate to={`${owner.basePath}/media/${id}${search}${hash}`} replace />;
  const flash = (state as { flash?: BookFlash } | null)?.flash;
  return (
    <>
      {flash && <BookFlashToast flash={flash} />}
      {media.data.media_type === "book" ? <BookDetail media={media.data} /> : <Detail media={media.data} />}
    </>
  );
}

function Detail({ media }: { media: MediaDetail }) {
  const mp = useModulePath();
  const entry = useEntryDetail(media.library_entry_id);
  const mobile = useIsMobile();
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
    <article className={mobile ? "space-y-3" : "space-y-6"}>
      {banner && (
        <img src={banner.url} alt="" className={`w-full rounded-lg object-cover ${mobile ? "h-24" : "h-32 sm:h-48"}`} />
      )}
      <header className={`flex gap-4 ${mobile ? "gap-3" : "flex-col sm:flex-row"}`}>
        {cover ? (
          <img src={cover.url} alt={`Cover of ${media.title}`} className={`shrink-0 self-start rounded-lg object-cover ${mobile ? "w-28" : "w-40"}`} />
        ) : (
          <div
            aria-hidden="true"
            className={`flex shrink-0 ${mobile ? "h-40 w-28" : "h-56 w-40"} items-center justify-center rounded-lg bg-slate-200 text-4xl text-slate-400 dark:bg-slate-800`}
          >
            {media.title.charAt(0).toUpperCase()}
          </div>
        )}
        <div className="min-w-0 space-y-3">
          <h1 className={mobile ? "text-xl font-bold" : "text-2xl font-bold"}>{media.title}</h1>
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
        <Section
          id="tags-heading"
          title="Genres and tags"
          defaultOpen
          headingClass="text-xs font-medium uppercase tracking-wide text-slate-500"
        >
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
        </Section>
      )}

      <LibraryPanel media={media} entry={entry} />
      {media.source === "manual" && (media.media_type === "anime" || media.media_type === "series") && (
        <ManualSeriesEpisodes media={media} />
      )}
      {(media.media_type === "anime" || media.media_type === "series") && <SeasonNamesEditor media={media} />}
      <MediaIntegrations mediaId={media.id} />

      <GroupsPanel mediaId={media.id} entryId={media.library_entry_id} />

      {(media.units.length > 0 || !!media.unit_count) && (
        <UnitList media={media} entryId={media.library_entry_id} completedIds={completed} seasonScores={seasonScores} />
      )}

      {hasTmdbId(media) && <WhereToWatch mediaId={media.id} />}

      {media.description && (
        <Section id="desc-heading" title="Description" className="space-y-1">
          <p className="whitespace-pre-line text-sm leading-relaxed">{media.description}</p>
        </Section>
      )}

      {aliases.length > 0 && (
        <Section id="aka-heading" title="Also known as" className="space-y-1">
          <ul aria-label="Alternative titles" className="space-y-0.5 text-sm text-slate-600 dark:text-slate-400">
            {aliases.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        </Section>
      )}

      {credits.length > 0 && (
        <Section id="credits-heading" title="Credits" className="space-y-1">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            {credits.map(([role, names]) => (
              <div key={role} className="contents">
                <dt className="text-slate-500">{label(role)}</dt>
                <dd>{names.join(", ")}</dd>
              </div>
            ))}
          </dl>
        </Section>
      )}

      {media.external_ids.length > 0 && (
        <Section id="src-heading" title="Sources" className="space-y-1">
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
        </Section>
      )}

      <FranchisePanel mediaId={media.id} />

      <SimilarWorks mediaId={media.id} />

      {media.relations.length > 0 && (
        <Section id="rel-heading" title="Related" className="space-y-1">
          <ul className="space-y-1 text-sm">
            {media.relations.map((r) => (
              <li key={`${r.relation_type}-${r.media.id}`}>
                <span className="mr-2 text-slate-500">{label(r.relation_type)}</span>
                <Link to={mp(`/media/${r.media.id}`)} className="text-brand-600 underline dark:text-brand-500">
                  {r.media.title}
                </Link>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </article>
  );
}
