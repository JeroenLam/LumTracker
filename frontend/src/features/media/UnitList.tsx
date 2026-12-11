import { useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { mediaType } from "@/config/mediaTypes";
import { useMarkUnits, type MediaDetail, type Unit } from "./api";
import { groupUnits, isUnreleased, type UnitGroup } from "./units";

const PAGE = 100;

interface Props {
  media: MediaDetail;
  entryId: number | null;
  completedIds: ReadonlySet<number>;
}

const small =
  "rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-brand-500 dark:border-slate-700 dark:hover:bg-slate-800";

export function UnitList({ media, entryId, completedIds }: Props) {
  const type = mediaType(media.media_type);
  const mark = useMarkUnits(media.id, entryId ?? 0);
  const groups = groupUnits(media.units);

  if (groups.length === 0) {
    return (
      <section aria-labelledby="units-heading" className="space-y-2">
        <h2 id="units-heading" className="text-lg font-semibold">
          {type.unit.plural.charAt(0).toUpperCase() + type.unit.plural.slice(1)}
        </h2>
        <p className="text-sm text-slate-500">
          {media.unit_count
            ? `${media.unit_count} ${type.unit.plural}, individual entries are not known yet.`
            : "No units known yet."}
        </p>
      </section>
    );
  }

  return (
    <section aria-labelledby="units-heading" className="space-y-4">
      <h2 id="units-heading" className="text-lg font-semibold">
        Units
      </h2>
      {entryId === null && (
        <p className="text-sm text-slate-500">Add this to your library to track individual units.</p>
      )}
      {mark.isError && <ErrorMessage error={mark.error} />}
      {groups.map((g) => (
        <Group
          key={g.key}
          group={g}
          verb={type.verb}
          single={type.single === true}
          trackable={entryId !== null}
          busy={mark.isPending}
          completedIds={completedIds}
          onToggle={(u, completed) => mark.mutate({ unit_ids: [u.id], completed })}
          onUpTo={(u) =>
            mark.mutate(
              // Numbers restart per season, so season groups mark by id.
              g.season > 0
                ? {
                    // Everything in earlier seasons of the same kind, then this season up to here.
                    unit_ids: groups
                      .filter((o) => o.kind === g.kind && o.season > 0 && o.season <= g.season)
                      .flatMap((o) => (o === g ? o.units.filter((x) => x.number <= u.number) : o.units))
                      .map((x) => x.id),
                    completed: true,
                  }
                : { through_number: u.number, kind: u.kind, completed: true },
            )
          }
        />
      ))}
    </section>
  );
}

function groupTitle(g: UnitGroup): string {
  const kind = g.kind.charAt(0).toUpperCase() + g.kind.slice(1) + "s";
  if (g.kind === "movie") return "Movie";
  return g.season > 0 ? `${kind}, season ${g.season}` : kind;
}

interface GroupProps {
  group: UnitGroup;
  verb: string;
  single: boolean;
  trackable: boolean;
  busy: boolean;
  completedIds: ReadonlySet<number>;
  onToggle: (u: Unit, completed: boolean) => void;
  onUpTo: (u: Unit) => void;
}

function Group({ group, verb, single, trackable, busy, completedIds, onToggle, onUpTo }: GroupProps) {
  const [shown, setShown] = useState(PAGE);
  const done = group.units.filter((u) => completedIds.has(u.id)).length;
  const visible = group.units.slice(0, shown);
  return (
    <div role="group" aria-label={groupTitle(group)}>
      <h3 className="mb-1 flex items-baseline gap-2 text-sm font-semibold">
        {groupTitle(group)}
        <span className="font-normal text-slate-500">
          {done} / {group.units.length}
        </span>
      </h3>
      <ul className="divide-y divide-slate-200 rounded-md border border-slate-200 dark:divide-slate-800 dark:border-slate-800">
        {visible.map((u) => {
          const checked = completedIds.has(u.id);
          const unreleased = isUnreleased(u);
          const label = `${group.kind.charAt(0).toUpperCase() + group.kind.slice(1)} ${u.number}`;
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
                  onChange={(e) => onToggle(u, e.target.checked)}
                  aria-label={`${checked ? "Unmark" : verb} ${label}`}
                  className="size-4 accent-brand-500"
                />
                <span className="truncate">
                  <span className="font-medium">{u.number}</span>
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
                  onClick={() => onUpTo(u)}
                >
                  Mark up to here
                </button>
              )}
            </li>
          );
        })}
      </ul>
      {shown < group.units.length && (
        <button type="button" className={`${small} mt-2`} onClick={() => setShown(shown + PAGE)}>
          Show more ({group.units.length - shown} remaining)
        </button>
      )}
    </div>
  );
}
