import { Link } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { useModulePath } from "@/modules/useCurrentModule";
import { useGames, usePlayers, usePlays } from "./api";
import { PlayItem } from "./PlayItem";
import { card, primary } from "./ui";

/** The Games landing page: counts, a quick "Log a play" and the latest plays with their winners. */
export function GamesHomePage() {
  const mp = useModulePath();
  const plays = usePlays({ limit: 10 });
  const games = useGames({ limit: 1 });
  const players = usePlayers();
  const count = (label: string, n: number | undefined, to?: string) => {
    const body = (
      <>
        <span className="block text-2xl font-semibold">{n ?? "-"}</span>
        <span className="text-sm text-slate-500">{label}</span>
      </>
    );
    return to ? (
      <Link to={mp(to)} className={`${card} block hover:border-brand-500`}>
        {body}
      </Link>
    ) : (
      <div className={card}>{body}</div>
    );
  };
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <PageTitle>Games</PageTitle>
        <Link to={mp("/plays/new")} className={`${primary} ml-auto`}>
          Log a play
        </Link>
      </div>
      <div className="grid grid-cols-3 gap-3" aria-label="Counts">
        {count("Games", games.data?.total, "/library")}
        {count("Players", players.data?.length, "/players")}
        {count("Plays", plays.data?.total)}
      </div>
      <h2 className="text-lg font-semibold">Recent plays</h2>
      {plays.isPending ? (
        <Spinner label="Loading plays" />
      ) : plays.isError ? (
        <ErrorMessage error={plays.error} />
      ) : plays.data.items.length === 0 ? (
        <p className="text-slate-500">
          No plays yet. Add a game and a few players, then log your first play.
        </p>
      ) : (
        <ul aria-label="Recent plays" className="space-y-2">
          {plays.data.items.map((p) => (
            <PlayItem key={p.id} play={p} />
          ))}
        </ul>
      )}
    </section>
  );
}
