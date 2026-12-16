import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { ColumnChart, HBarChart } from "@/features/stats/charts";
import { periodLabel } from "@/features/stats/format";
import { useModulePath } from "@/modules/useCurrentModule";
import { useGames, useGroups, usePlayers } from "./api";
import type { GameKind } from "./api";
import { Tip } from "./DataTable";
import { HeadToHeadTable } from "./HeadToHead";
import { KINDS } from "./kinds";
import { GamesTable, GroupsTable, PlayersTable } from "./StatsTables";
import { useGameStats, type GameStatsOut } from "./statsApi";
import { formatHours, pct } from "./statsFormat";
import { card, field, hint, primary, secondary } from "./ui";

/** A positive integer from a query parameter, else `undefined`. */
function idParam(raw: string | null): number | undefined {
  const n = Number(raw);
  return raw && Number.isInteger(n) && n > 0 ? n : undefined;
}

function Tile({ label, children, sub }: { label: ReactNode; children: ReactNode; sub?: ReactNode }) {
  return (
    <div className={card}>
      <dt className="text-sm text-slate-600 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums">{children}</dd>
      {sub && <dd className="mt-0.5 text-sm text-slate-600 dark:text-slate-400">{sub}</dd>}
    </div>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-2">
      <h2 id={id} className="text-lg font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

function Overview({ stats, onPickGame }: { stats: GameStatsOut; onPickGame: (id: number) => void }) {
  const t = stats.totals;
  const top = stats.by_game[0];
  return (
    <dl aria-label="Overview" className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
      <Tile label="Plays">{t.plays}</Tile>
      <Tile
        label="Hours played"
        sub={t.plays_with_duration < t.plays ? `${t.plays_with_duration} of ${t.plays} plays timed` : undefined}
      >
        {formatHours(t.hours_played)}
      </Tile>
      {stats.has_me && (
        <>
          <Tile
            label="My record (W-L-D)"
            sub={t.my_win_rate === null ? "No decided plays" : `${pct(t.my_win_rate)} win rate`}
          >
            {t.my_wins}-{t.my_losses}-{t.my_draws}
          </Tile>
          <Tile label="Cooperative">
            {t.cooperative_plays === 0 ? "–" : `${t.cooperative_won} won - ${t.cooperative_lost} lost`}
          </Tile>
        </>
      )}
      <Tile label="Most played game" sub={top ? `${top.plays} ${top.plays === 1 ? "play" : "plays"}` : undefined}>
        {top ? (
          <button
            type="button"
            onClick={() => onPickGame(top.game_id)}
            aria-label={`Show stats for ${top.name} only`}
            className="text-left text-lg font-semibold text-brand-700 hover:underline dark:text-brand-500"
          >
            {top.name}
          </button>
        ) : (
          "–"
        )}
      </Tile>
      {stats.has_me && (
        <Tile
          label={
            <>
              Undecided plays{" "}
              <Tip label="What are undecided plays?">
                Plays without a winner, for example an unfinished game. They count as played but are
                neither a win, a loss nor a draw, so they stay out of every win rate.
              </Tip>
            </>
          }
        >
          {t.my_undecided}
        </Tile>
      )}
    </dl>
  );
}

function Empty({ filtered, onClear, mp }: { filtered: boolean; onClear: () => void; mp: (p: string) => string }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
      <p className="text-slate-700 dark:text-slate-300">
        {filtered
          ? "No plays match these filters."
          : "No plays yet. Log your first play to see how you do against everyone you play with."}
      </p>
      <div className="mt-3 flex flex-wrap justify-center gap-2">
        {filtered && (
          <button type="button" className={secondary} onClick={onClear}>
            Clear filters
          </button>
        )}
        <Link to={mp("/plays/new")} className={primary}>
          Log a play
        </Link>
      </div>
    </div>
  );
}

/** Win/loss statistics against the application user; the filters live in the URL. */
export function GamesStatsPage() {
  const mp = useModulePath();
  const [sp, setSp] = useSearchParams();
  const rawYear = Number(sp.get("year"));
  const year = Number.isInteger(rawYear) && rawYear >= 1900 && rawYear <= 2200 ? rawYear : undefined;
  const gameId = idParam(sp.get("game"));
  const playerId = idParam(sp.get("player"));
  const groupId = idParam(sp.get("group"));
  const kind: GameKind | undefined = KINDS.find((k) => k.value === sp.get("kind"))?.value;
  const query = useGameStats({ year, gameId, playerId, groupId, kind });
  // The game picker lists the games of the chosen kind only.
  const gameOptions = useGames({ limit: 200, sort: "name", archived: "include", kind });
  const playerOptions = usePlayers("include");
  // Archived groups are hidden from the picker unless the URL selects one (their history stays).
  const groupOptions = useGroups("include");

  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(sp);
    if (value) next.set(key, value);
    else next.delete(key);
    setSp(next);
  };
  const filtered =
    year !== undefined || gameId !== undefined || playerId !== undefined || groupId !== undefined || kind !== undefined;
  const clear = () => {
    const next = new URLSearchParams(sp);
    for (const k of ["year", "game", "player", "group", "kind"]) next.delete(k);
    setSp(next);
  };

  const stats = query.data;
  const years = stats
    ? year && !stats.activity.available_years.includes(year)
      ? [year, ...stats.activity.available_years]
      : stats.activity.available_years
    : year
      ? [year]
      : [];
  const games = gameOptions.data?.items ?? [];
  const players = (playerOptions.data ?? []).filter((p) => !p.is_me);
  const groups = (groupOptions.data ?? []).filter((g) => !g.archived || g.id === groupId);
  const filters = (
    <div className="flex flex-wrap items-end gap-3" role="group" aria-label="Filters">
      <label className="flex max-w-full min-w-0 flex-col gap-1 text-sm">
        Period
        <select value={year ?? ""} onChange={(e) => setParam("year", e.target.value)} className={`${field} max-w-full`}>
          <option value="">All time</option>
          {years.map((y) => (
            <option key={y} value={y}>
              {y}
            </option>
          ))}
        </select>
      </label>
      <label className="flex max-w-full min-w-0 flex-col gap-1 text-sm">
        Group
        <select
          value={groupId ?? ""}
          onChange={(e) => setParam("group", e.target.value)}
          className={`${field} max-w-full`}
        >
          <option value="">All groups</option>
          {groupId !== undefined && !groups.some((g) => g.id === groupId) && (
            <option value={groupId}>Group {groupId}</option>
          )}
          {groups.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name}
              {g.archived ? " (archived)" : ""}
            </option>
          ))}
        </select>
      </label>
      <label className="flex max-w-full min-w-0 flex-col gap-1 text-sm">
        Kind
        <select value={kind ?? ""} onChange={(e) => setParam("kind", e.target.value)} className={`${field} max-w-full`}>
          <option value="">All kinds</option>
          {KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
      </label>
      <label className="flex max-w-full min-w-0 flex-col gap-1 text-sm">
        Game
        <select value={gameId ?? ""} onChange={(e) => setParam("game", e.target.value)} className={`${field} max-w-full`}>
          <option value="">All games</option>
          {gameId !== undefined && !games.some((g) => g.id === gameId) && <option value={gameId}>Game {gameId}</option>}
          {games.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name}
            </option>
          ))}
        </select>
      </label>
      <label className="flex max-w-full min-w-0 flex-col gap-1 text-sm">
        Opponent
        <select value={playerId ?? ""} onChange={(e) => setParam("player", e.target.value)} className={`${field} max-w-full`}>
          <option value="">Everyone</option>
          {playerId !== undefined && !players.some((p) => p.id === playerId) && (
            <option value={playerId}>Player {playerId}</option>
          )}
          {players.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      {filtered && (
        <button type="button" className={secondary} onClick={clear}>
          Clear filters
        </button>
      )}
    </div>
  );

  let body: ReactNode;
  if (!stats) {
    body = query.isError ? <ErrorMessage error={query.error} /> : <Spinner label="Loading stats" />;
  } else if (stats.totals.plays === 0) {
    body = <Empty filtered={filtered} onClear={clear} mp={mp} />;
  } else {
    const a = stats.activity;
    body = (
      <>
        {!stats.has_me && (
          <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
            Your own player does not exist yet, so there are no head-to-head figures. Log your first play to
            start.{" "}
            <Link to={mp("/plays/new")} className="font-medium underline">
              Log a play
            </Link>
          </p>
        )}
        <Overview stats={stats} onPickGame={(id) => setParam("game", String(id))} />
        {stats.has_me && (
          <Section id="h2h-h" title="Head to head">
            {stats.head_to_head.length === 0 ? (
              <p className="text-slate-600 dark:text-slate-400">
                {filtered ? "No plays together with other players match these filters." : "You have not played with anyone else yet."}
              </p>
            ) : (
              <HeadToHeadTable rows={stats.head_to_head} />
            )}
          </Section>
        )}
        {groupId === undefined && stats.groups.length > 0 && (
          <Section id="groups-h" title="Groups">
            <p className={hint}>Each play group with the other filters applied. Select one to see only its plays.</p>
            <GroupsTable rows={stats.groups} onPick={(id) => setParam("group", String(id))} />
          </Section>
        )}
        <Section id="games-h" title="By game">
          <p className={hint}>Select a game to filter every figure on this page to it.</p>
          <GamesTable rows={stats.by_game} onPick={(id) => setParam("game", String(id))} />
        </Section>
        <Section id="players-h" title="Players">
          <PlayersTable rows={stats.players} />
        </Section>
        <Section id="activity-h" title="Activity">
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="lg:col-span-2">
              <ColumnChart
                title={a.granularity === "month" ? `Plays per month in ${stats.filters.year}` : "Plays per year"}
                unit="plays"
                data={a.periods.map((p) => ({ label: periodLabel(p.period), value: p.plays }))}
                shortLabel={(l) => (a.granularity === "month" ? l.slice(0, 3) : l)}
              />
            </div>
            <HBarChart
              title="Most played games"
              unit="plays"
              data={a.most_played_games.map((g) => ({ label: g.name, value: g.plays }))}
            />
            <HBarChart
              title="Frequent opponents"
              unit="plays together"
              data={a.frequent_opponents.map((o) => ({ label: o.name, value: o.plays }))}
            />
          </div>
        </Section>
      </>
    );
  }

  return (
    <section className="space-y-4">
      <PageTitle>Game stats</PageTitle>
      {filters}
      {body}
    </section>
  );
}
