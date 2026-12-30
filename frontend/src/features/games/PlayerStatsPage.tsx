import type { ReactNode } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { useModulePath } from "@/modules/useCurrentModule";
import { Tip } from "./DataTable";
import { FinishingComparison } from "./FinishingComparison";
import { HeadToHeadTable } from "./HeadToHead";
import { PlayerPlacement } from "./PlayerPlacement";
import { PlayerRating } from "./RatingParts";
import { PlayerGamesTable } from "./StatsTables";
import { playerGameRows, type GameStatsOut } from "./statsApi";
import { formatHours, num } from "./statsFormat";
import { LOW_SAMPLE_MIN_DECIDED } from "./sampleSize";
import { RateText } from "./SampleMarker";
import { Section, Tile } from "./statsParts";
import { NoPlays, StatsFrame } from "./StatsFrame";
import { carriedSearch, idParam } from "./statsQuery";
import { useStatsView } from "./useStatsView";
import { hint, primary, secondary } from "./ui";

const coop = (won: number, lost: number) => (won + lost === 0 ? "–" : `${won} won - ${lost} lost`);

/** `/games/players/:id/stats`; an id that is not a positive integer goes back to the game stats. */
export function PlayerStatsRoute() {
  const mp = useModulePath();
  const { id } = useParams();
  const playerId = idParam(id);
  if (playerId === undefined) return <Navigate replace to={mp("/stats/players")} />;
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
  const view = useStatsView(playerId);
  const { f, filtered, clear, setParam, players, sp, stats } = view;
  const player = players.find((p) => p.id === playerId);
  const row = stats?.players.find((p) => p.player_id === playerId);
  const name = player?.name ?? row?.name ?? `Player ${playerId}`;
  const isMe = player?.is_me ?? row?.is_me ?? false;
  const back = `${mp("/stats/players")}${carriedSearch(sp)}`;
  const filters = { year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind };

  return (
    <StatsFrame title={`Player stats: ${name}`} current="players" view={view}>
      {(loaded: GameStatsOut): ReactNode => {
        const r = loaded.players.find((p) => p.player_id === playerId);
        if (!r) {
          return (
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
                  Back to player stats
                </Link>
              </div>
            </div>
          );
        }
        if (loaded.totals.plays === 0) return <NoPlays filtered={filtered} onClear={clear} />;
        const versus = loaded.head_to_head.filter((h) => h.player_id === playerId);
        return (
          <>
            {isMe && <p className={hint}>This is you: your record across all your plays, with the filters applied.</p>}
            <Overview stats={loaded} playerId={playerId} />
            <p className={hint}>
              Win rates on fewer than {LOW_SAMPLE_MIN_DECIDED} decided plays are muted and marked "few plays". The
              figure is the same; it just is not reliable yet.
            </p>
            <Section id="placement-h" title={`Where ${name} places`}>
              <PlayerPlacement playerId={playerId} filters={filters} onPick={(id) => setParam("game", String(id))} />
            </Section>
            <Section id="comparisons-h" title={`Finishing against ${name}`}>
              <FinishingComparison playerId={playerId} name={name} filters={filters} />
            </Section>
            <Section id="rating-h" title={`${name} rating`}>
              <PlayerRating playerId={playerId} filters={filters} />
            </Section>
            {!isMe && loaded.has_me && (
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
              <PlayerGamesTable
                rows={playerGameRows(loaded, playerId, isMe)}
                onPick={(id) => setParam("game", String(id))}
              />
            </Section>
          </>
        );
      }}
    </StatsFrame>
  );
}
