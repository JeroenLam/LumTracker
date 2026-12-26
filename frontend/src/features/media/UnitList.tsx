import { Section } from "@/components/Section";
import { useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { mediaType } from "@/config/mediaTypes";
import { SCORE_OPTIONS, scoreToStars, starsToScore } from "@/features/library/score";
import {
  useClearSeasonScore,
  useMarkUnits,
  useSetSeasonScore,
  type MediaDetail,
  type Unit,
} from "./api";
import {
  episodeCode,
  groupUnits,
  isSeasonal,
  isUnreleased,
  seasonFacts,
  seasonName,
  storedSeasonName,
  type UnitGroup,
} from "./units";

const PAGE = 100;
/** Up to this many seasons everything starts expanded; beyond it only the current season. */
const EXPAND_ALL_UP_TO = 3;

interface Props {
  media: MediaDetail;
  entryId: number | null;
  completedIds: ReadonlySet<number>;
  /** The user's per-season scores (canonical 0-100) keyed by season number. */
  seasonScores?: ReadonlyMap<number, number>;
}

const small =
  "rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-brand-500 dark:border-slate-700 dark:hover:bg-slate-800";

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Whether a group is one season of a series (as opposed to "all episodes" of an anime). */
function seasonal(g: UnitGroup, units: readonly Unit[]): boolean {
  return g.kind === "episode" && isSeasonal(units, g.kind);
}

function groupTitle(g: UnitGroup, isSeason: boolean, name: string | null): string {
  if (g.kind === "movie") return "Movie";
  if (isSeason) return seasonName(g.season, name);
  const kind = cap(g.kind) + "s";
  return g.season > 0 ? `${kind}, season ${g.season}` : kind;
}

/** "S02E05" for episodes of a seasonal series, else "Episode 5". */
function unitLabel(g: UnitGroup, u: Unit, isSeason: boolean): string {
  return isSeason ? episodeCode(g.season, u.number) : `${cap(g.kind)} ${u.number}`;
}

export function UnitList({ media, entryId, completedIds, seasonScores }: Props) {
  const type = mediaType(media.media_type);
  const mark = useMarkUnits(media.id, entryId ?? 0);
  const groups = groupUnits(media.units);
  const [override, setOverride] = useState<Record<string, boolean>>({});

  if (groups.length === 0) {
    return (
      <Section id="units-heading" title={cap(type.unit.plural)}>
        <p className="text-sm text-slate-500">
          {media.unit_count
            ? `${media.unit_count} ${type.unit.plural}, individual entries are not known yet.`
            : "No units known yet."}
        </p>
      </Section>
    );
  }

  const seasons = groups.filter((g) => seasonal(g, media.units));
  // The season to keep open: the first regular one with unwatched episodes, else the last one.
  const regular = seasons.filter((g) => g.season > 0);
  const current =
    regular.find((g) => g.units.some((u) => !completedIds.has(u.id))) ?? regular.at(-1) ?? seasons[0];
  const isOpen = (g: UnitGroup) =>
    override[g.key] ?? (seasons.length <= EXPAND_ALL_UP_TO || g === current);
  const jump = (g: UnitGroup) => {
    setOverride((o) => ({ ...o, [g.key]: true }));
    document.getElementById(`season-${g.key}`)?.scrollIntoView?.({ block: "start" });
  };

  return (
    <Section id="units-heading" title="Units" className="space-y-4">
      {entryId === null && (
        <p className="text-sm text-slate-500">Add this to your library to track individual units.</p>
      )}
      {mark.isError && <ErrorMessage error={mark.error} />}
      {seasons.length > 1 && (
        <nav aria-label="Seasons" className="flex flex-wrap gap-1.5">
          {seasons.map((g) => (
            <button
              key={g.key}
              type="button"
              className={small}
              aria-label={`Go to ${seasonName(g.season, storedSeasonName(media.season_names, g.season))}`}
              onClick={() => jump(g)}
            >
              {g.season === 0 ? "Specials" : g.season}
            </button>
          ))}
        </nav>
      )}
      {groups.map((g) => {
        const isSeason = seasonal(g, media.units);
        return (
          <Group
            key={g.key}
            group={g}
            isSeason={isSeason}
            open={!isSeason || isOpen(g)}
            onOpen={(open) => setOverride((o) => ({ ...o, [g.key]: open }))}
            verb={type.verb}
            single={type.single === true}
            trackable={entryId !== null}
            busy={mark.isPending}
            completedIds={completedIds}
            entryId={entryId}
            mediaId={media.id}
            seasonScore={seasonScores?.get(g.season) ?? null}
            storedName={storedSeasonName(media.season_names, g.season)}
            onToggle={(u, completed) => mark.mutate({ unit_ids: [u.id], completed })}
            onSeason={(completed) =>
              mark.mutate({
                unit_ids: g.units.filter((u) => !completed || !isUnreleased(u)).map((u) => u.id),
                completed,
              })
            }
            onUpTo={(u) =>
              mark.mutate(
                // Numbers restart per season, so season groups mark by id.
                isSeason && g.season > 0
                  ? {
                      // Everything in earlier seasons of the same kind, then this season up to here.
                      unit_ids: groups
                        .filter((o) => o.kind === g.kind && o.season > 0 && o.season <= g.season)
                        .flatMap((o) => (o === g ? o.units.filter((x) => x.number <= u.number) : o.units))
                        .map((x) => x.id),
                      completed: true,
                    }
                  : isSeason
                    ? { unit_ids: g.units.filter((x) => x.number <= u.number).map((x) => x.id), completed: true }
                    : { through_number: u.number, kind: u.kind, completed: true },
              )
            }
          />
        );
      })}
    </Section>
  );
}

interface GroupProps {
  group: UnitGroup;
  isSeason: boolean;
  open: boolean;
  onOpen: (open: boolean) => void;
  verb: string;
  single: boolean;
  trackable: boolean;
  busy: boolean;
  completedIds: ReadonlySet<number>;
  entryId: number | null;
  mediaId: number;
  seasonScore: number | null;
  /** The user's name for this season, or null. */
  storedName: string | null;
  onToggle: (u: Unit, completed: boolean) => void;
  onSeason: (completed: boolean) => void;
  onUpTo: (u: Unit) => void;
}

function Group(props: GroupProps) {
  const { group, isSeason, open, onOpen, verb, single, trackable, busy, completedIds } = props;
  const [shown, setShown] = useState(PAGE);
  const done = group.units.filter((u) => completedIds.has(u.id)).length;
  const total = group.units.length;
  const visible = group.units.slice(0, shown);
  const title = groupTitle(group, isSeason, props.storedName);
  const facts = seasonFacts(group.units);
  const allDone = total > 0 && done === total;
  return (
    <div role="group" aria-label={title} id={`season-${group.key}`} className="scroll-mt-4">
      <div className="mb-1 flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 className="flex items-baseline gap-2 text-sm font-semibold">
          {isSeason ? (
            <button
              type="button"
              aria-expanded={open}
              aria-label={`${open ? "Collapse" : "Expand"} ${title}`}
              onClick={() => onOpen(!open)}
              className="flex items-baseline gap-2 rounded focus-visible:outline-2 focus-visible:outline-brand-500"
            >
              <span aria-hidden="true">{open ? "▾" : "▸"}</span>
              {title}
            </button>
          ) : (
            title
          )}
          <span className="font-normal text-slate-500">
            {done} / {total}
          </span>
          {isSeason && (
            <span className="font-normal text-slate-500">
              {[facts.year, `${facts.count} episode${facts.count === 1 ? "" : "s"}`].filter(Boolean).join(" · ")}
            </span>
          )}
        </h3>
        {isSeason && (
          <div
            role="progressbar"
            aria-label={`${title} progress`}
            aria-valuemin={0}
            aria-valuemax={total}
            aria-valuenow={done}
            className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
          >
            <div className="h-full bg-brand-500" style={{ width: `${total ? (done / total) * 100 : 0}%` }} />
          </div>
        )}
        {isSeason && trackable && (
          <button
            type="button"
            disabled={busy}
            className={small}
            aria-label={allDone ? `Mark ${title} unwatched` : `Mark ${title} watched`}
            onClick={() => props.onSeason(!allDone)}
          >
            {allDone ? "Mark season unwatched" : "Mark season watched"}
          </button>
        )}
        {isSeason && props.entryId !== null && (
          <SeasonScore
            title={title}
            season={group.season}
            entryId={props.entryId}
            mediaId={props.mediaId}
            score={props.seasonScore}
          />
        )}
      </div>
      {open && (
        <>
          <ul className="divide-y divide-slate-200 rounded-md border border-slate-200 dark:divide-slate-800 dark:border-slate-800">
            {visible.map((u) => {
              const checked = completedIds.has(u.id);
              const unreleased = isUnreleased(u);
              const label = unitLabel(group, u, isSeason);
              return (
                <li
                  key={u.id}
                  data-unreleased={unreleased || undefined}
                  className={`flex flex-wrap items-center gap-2 px-3 py-1.5 text-sm ${
                    unreleased ? "italic text-slate-400 dark:text-slate-500" : ""
                  }`}
                >
                  <label className="flex min-w-0 flex-1 items-center gap-2">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={!trackable || busy}
                      onChange={(e) => props.onToggle(u, e.target.checked)}
                      aria-label={`${checked ? "Unmark" : verb} ${label}`}
                      className="size-4 accent-brand-500"
                    />
                    <span className="truncate">
                      <span className="font-medium">{isSeason ? episodeCode(group.season, u.number) : u.number}</span>
                      {u.title ? ` ${u.title}` : ""}
                    </span>
                  </label>
                  {unreleased && <span className="text-xs">Unreleased</span>}
                  {u.released_at && !unreleased && (
                    <time dateTime={u.released_at} className="text-xs text-slate-500">
                      {u.released_at.slice(0, 10)}
                    </time>
                  )}
                  {trackable && !checked && !single && (
                    <button
                      type="button"
                      disabled={busy}
                      className={small}
                      aria-label={`Mark up to ${label}`}
                      onClick={() => props.onUpTo(u)}
                    >
                      Mark up to here
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
          {shown < total && (
            <button type="button" className={`${small} mt-2`} onClick={() => setShown(shown + PAGE)}>
              Show more ({total - shown} remaining)
            </button>
          )}
        </>
      )}
    </div>
  );
}

function SeasonScore(props: {
  title: string;
  season: number;
  entryId: number;
  mediaId: number;
  score: number | null;
}) {
  const set = useSetSeasonScore(props.mediaId, props.entryId);
  const clear = useClearSeasonScore(props.mediaId, props.entryId);
  const error = set.error ?? clear.error;
  return (
    <label className="flex items-center gap-1 text-xs text-slate-500">
      Score
      <select
        aria-label={`Score for ${props.title}`}
        value={String(scoreToStars(props.score) ?? "")}
        disabled={set.isPending || clear.isPending}
        onChange={(e) => {
          if (e.target.value === "") clear.mutate(props.season);
          else set.mutate({ season: props.season, score: starsToScore(Number(e.target.value)) ?? 0 });
        }}
        className="rounded border border-slate-300 bg-white px-1 py-0.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
      >
        <option value="">No score</option>
        {SCORE_OPTIONS.map((s) => (
          <option key={s} value={s}>
            {s}
          </option>
        ))}
      </select>
      {error && <ErrorMessage error={error} />}
    </label>
  );
}
