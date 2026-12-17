import type { ReactNode } from "react";
import { Link, Navigate, useParams, useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { useModulePath } from "@/modules/useCurrentModule";
import { useGames, useGroups, usePlayers } from "./api";
import { Tip } from "./DataTable";
import { HeadToHeadTable } from "./HeadToHead";
import { PlayerPlacement } from "./PlayerPlacement";
import { PlayerRating } from "./RatingParts";
import { PlayerGamesTable } from "./StatsTables";
import { playerGameRows, useGameStats, type GameStatsOut } from "./statsApi";
import { formatHours, num } from "./statsFormat";
import { LOW_SAMPLE_MIN_DECIDED } from "./sampleSize";
import { RateText } from "./SampleMarker";
import { Section, StatsFilters, Tile } from "./statsParts";
import { carriedSearch, idParam, isFiltered, readFilters, withFilter, withoutFilters } from "./statsQuery";
import { hint, primary, secondary } from "./ui";

const coop = (won: number, lost: number) => (won + lost === 0 ? "–" : `${won} won - ${lost} lost`);

/** `/games/players/:id/stats`; an id that is not a positive integer goes back to the game stats. */
export function PlayerStatsRoute() {
  const mp = useModulePath();
  const { id } = useParams();
  const playerId = idParam(id);
  if (playerId === undefined) return <Navigate replace to={mp("/stats")} />;
  return <PlayerStatsPage playerId={playerId} />;
}

function Overview({ stats, playerId }: { stats: GameStatsOut; playerId: number }) {
  const row = stats.players.find((p) => p.player_id === playerId);
  if (!row) return null;
  return (
    <dl aria-label="Player overview" className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
      <Tile label="Plays">{row.plays}</Tile>
      <Tile
        label="Record (W-L-D)"
        sub={
          row.win_rate === null ? (
            "No decided plays"
          ) : (
            <RateText rate={row.win_rate} decided={row.wins + row.losses + row.draws} label=" win rate" />
          )
        }
      >
        {row.wins}-{row.losses}-{row.draws}
      </Tile>
      <Tile
        label="Hours played"
        sub={
          stats.totals.plays_with_duration < stats.totals.plays
            ? `${stats.totals.plays_with_duration} of ${stats.totals.plays} plays timed`
            : undefined
        }
      >
        {formatHours(stats.totals.hours_played)}
      </Tile>
      <Tile label="Average rank">
        {num(row.average_rank)}
      </Tile>
      <Tile label="Average score">
        {num(row.average_score)}
      </Tile>
      <Tile label="Cooperative">{coop(row.cooperative_won, row.cooperative_lost)}</Tile>
      <Tile
        label={
          <>
            Undecided plays{" "}
            <Tip label="What are undecided plays?">
              Plays without a winner, for example an unfinished game. They count as played but are neither a win,
              a loss nor a draw, so they stay out of the win rate.
            </Tip>
          </>
        }
      >
        {row.undecided}
      </Tile>
    </dl>
  );
}

/** `/games/players/:id/stats`: one player's record across their plays, per game and versus me. */
export function PlayerStatsPage({ playerId }: { playerId: number }) {
  const mp = useModulePath();
  const [sp, setSp] = useSearchParams();
  const f = readFilters(sp);
  const filtered = isFiltered(f);
  const query = useGameStats({ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind, playerId });
  const gameOptions = useGames({ limit: 200, sort: "name", archived: "include", kind: f.kind });
  const groupOptions = useGroups("include");
  const playerOptions = usePlayers("include");

  const setParam = (key: Parameters<typeof withFilter>[1], value: string) => setSp(withFilter(sp, key, value));
  const clear = () => setSp(withoutFilters(sp));
  const back = `${mp("/stats")}${carriedSearch(sp)}`;

  const stats = query.data;
  const player = playerOptions.data?.find((p) => p.id === playerId);
  const row = stats?.players.find((p) => p.player_id === playerId);
  const name = player?.name ?? row?.name ?? `Player ${playerId}`;
  const isMe = player?.is_me ?? row?.is_me ?? false;
  const years = stats
    ? f.year && !stats.activity.available_years.includes(f.year)
      ? [f.year, ...stats.activity.available_years]
      : stats.activity.available_years
    : f.year
      ? [f.year]
      : [];
  const games = gameOptions.data?.items ?? [];
  const groups = (groupOptions.data ?? []).filter((g) => !g.archived || g.id === f.groupId);

  let body: ReactNode;
  if (!stats) {
    body = query.isError ? <ErrorMessage error={query.error} /> : <Spinner label="Loading stats" />;
  } else if (!row) {
    body = (
      <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
        <p className="text-slate-700 dark:text-slate-300">
          {filtered ? `${name} has no plays that match these filters.` : `${name} is not in any play yet.`}
        </p>
        <div className="mt-3 flex flex-wrap justify-center gap-2">
          {filtered && (
            <button type="button" className={secondary} onClick={clear}>
              Clear filters
            </button>
          )}
          <Link to={back} className={primary}>
            Back to game stats
          </Link>
        </div>
      </div>
    );
  } else {
    const versus = stats.head_to_head.filter((h) => h.player_id === playerId);
    body = (
      <>
        {isMe && <p className={hint}>This is you: your record across all your plays, with the filters applied.</p>}
        <Overview stats={stats} playerId={playerId} />
        <p className={hint}>
          Win rates on fewer than {LOW_SAMPLE_MIN_DECIDED} decided plays are muted and marked "few plays". The
          figure is the same; it just is not reliable yet.
        </p>
        <Section id="placement-h" title={`Where ${name} places`}>
          <PlayerPlacement
            playerId={playerId}
            filters={{ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind }}
            onPick={(id) => setParam("game", String(id))}
          />
        </Section>
        <Section id="rating-h" title={`${name} rating`}>
          <PlayerRating
            playerId={playerId}
            filters={{ year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind }}
          />
        </Section>
        {!isMe && stats.has_me && (
          <Section id="versus-h" title="Head to head versus me">
            {versus.length === 0 ? (
              <p className="text-slate-600 dark:text-slate-400">No plays together with you match these filters.</p>
            ) : (
              <HeadToHeadTable rows={versus} />
            )}
          </Section>
        )}
        <Section id="games-h" title={`${name} by game`}>
          <p className={hint}>
            Plays with {name} in each game. Wins and win rate count competitive plays only. Select a game to filter
            every figure on this page to it.
          </p>
          <PlayerGamesTable rows={playerGameRows(stats, playerId, isMe)} onPick={(id) => setParam("game", String(id))} />
        </Section>
      </>
    );
  }

  return (
    <section className="space-y-4">
      <div className="space-y-1">
        <Link to={back} className="text-sm text-brand-700 underline-offset-2 hover:underline dark:text-brand-500">
          ← Game stats
        </Link>
        <PageTitle>Player stats: {name}</PageTitle>
      </div>
      <StatsFilters
        values={f}
        years={years}
        games={games}
        groups={groups}
        onChange={setParam}
        onClear={clear}
        filtered={filtered}
      />
      {body}
    </section>
  );
}
