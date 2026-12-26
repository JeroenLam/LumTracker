import { LOW_SAMPLE_MIN_DECIDED } from "./sampleSize";
import { GameRatings } from "./RatingParts";
import { RivalryMatrix } from "./RivalryMatrix";
import { GamesTable } from "./StatsTables";
import { Section } from "./statsParts";
import { NoPlays, StatsFrame } from "./StatsFrame";
import { hint } from "./ui";
import { useStatsView } from "./useStatsView";

/** `/games/stats/games`: the figures per game, who beats whom, and the ratings, with the page filters. */
export function GameStatsPage() {
  const view = useStatsView();
  const { f, filtered, clear, setParam } = view;
  const filters = { year: f.year, gameId: f.gameId, groupId: f.groupId, kind: f.kind };
  return (
    <StatsFrame title="Game stats" current="games" view={view}>
      {(stats) =>
        stats.totals.plays === 0 ? (
          <NoPlays filtered={filtered} onClear={clear} />
        ) : (
          <>
            <p className={hint}>
              Win rates on fewer than {LOW_SAMPLE_MIN_DECIDED} decided plays are muted and marked "few plays". The figure
              is the same; it just is not reliable yet.
            </p>
            <Section id="games-h" title="By game">
              <p className={hint}>Select a game to filter every figure on this page to it.</p>
              <GamesTable rows={stats.by_game} onPick={(id) => setParam("game", String(id))} />
            </Section>
            <Section id="rivalries-h" title="Who beats whom">
              <RivalryMatrix filter={filters} />
            </Section>
            <Section id="ratings-h" title="Ratings">
              <GameRatings filters={filters} />
            </Section>
          </>
        )
      }
    </StatsFrame>
  );
}
