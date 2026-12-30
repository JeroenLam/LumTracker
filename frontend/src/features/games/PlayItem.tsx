import { Link } from "react-router-dom";
import { useModulePath } from "@/modules/useCurrentModule";
import type { Play } from "./api";
import { formatDateTime, outcomeText } from "./format";
import { hint } from "./ui";
import { sortResults } from "./playResults";

/** One play in a history list: date, game, outcome, and each player's score or rank. */
export function PlayItem({ play, showGame = true }: { play: Play; showGame?: boolean }) {
  const mp = useModulePath();
  const winners = new Set(play.results.filter((r) => r.is_winner).map((r) => r.player_id));
  const results = sortResults(play.results);
  return (
    <li className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        {showGame && (
          <Link to={mp(`/${play.game_id}`)} className="font-medium hover:text-brand-600 dark:hover:text-brand-500">
            {play.game_name}
          </Link>
        )}
        <span className={hint}>{formatDateTime(play.played_at)}</span>
        {play.cooperative && (
          <span className="rounded bg-slate-100 px-1.5 text-xs dark:bg-slate-800">Cooperative</span>
        )}
        {play.group_name && (
          <span className="rounded bg-brand-50 px-1.5 text-xs text-brand-700 dark:bg-slate-800 dark:text-brand-500">
            {play.group_name}
          </span>
        )}
        <Link
          to={mp(`/plays/${play.id}/edit`)}
          aria-label={`Edit the play of ${play.game_name} on ${formatDateTime(play.played_at)}`}
          className="ml-auto inline-flex min-h-11 items-center px-2 text-sm text-brand-600 hover:underline dark:text-brand-500"
        >
          Edit
        </Link>
      </div>
      <p className="text-sm font-medium">{outcomeText(play)}</p>
      <ul aria-label="Players" className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-sm text-slate-600 dark:text-slate-400">
        {results.map((r) => (
          <li key={r.player_id} className={!play.cooperative && winners.has(r.player_id) ? "font-semibold text-slate-900 dark:text-slate-100" : ""}>
            <Link to={mp(`/players/${r.player_id}/stats`)} className="hover:text-brand-600 hover:underline dark:hover:text-brand-500">
              {r.player_name}
            </Link>
            {r.rank !== null && ` (#${r.rank})`}
            {r.score !== null && `: ${r.score}`}
          </li>
        ))}
      </ul>
      {(play.location || play.duration_minutes !== null) && (
        <p className={`mt-1 ${hint}`}>
          {[play.location, play.duration_minutes !== null ? `${play.duration_minutes} min` : null]
            .filter(Boolean)
            .join(" - ")}
        </p>
      )}
      {play.notes && <p className={`mt-1 whitespace-pre-line ${hint}`}>{play.notes}</p>}
    </li>
  );
}
