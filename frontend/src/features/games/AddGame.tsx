import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { useModulePath } from "@/modules/useCurrentModule";
import { useAddFromBgg, useAddFromSteam, useBggSearch, useCreateGame, useSteamSearch } from "./api";
import { BggAttribution, SteamAttribution } from "./Attribution";
import { GameForm } from "./GameForm";
import { field, hint, primary, secondary } from "./ui";

type Tab = "bgg" | "steam" | "manual";

/**
 * Add a game from a BoardGameGeek search, a Steam store search or by hand. Without BGG access the
 * BGG tab falls back to the form; a Steam search that is switched off says why.
 */
export function AddGame({ onDone }: { onDone: (gameId: number) => void }) {
  const [tab, setTab] = useState<Tab>("bgg");
  const tabClass = (t: Tab) =>
    `min-h-11 flex-1 rounded-md px-3 text-sm font-medium ${
      tab === t ? "bg-brand-600 text-white" : "border border-slate-300 dark:border-slate-700"
    }`;

  return (
    <div className="space-y-3">
      <div role="tablist" aria-label="How to add a game" className="flex flex-wrap gap-2">
        <button role="tab" type="button" aria-selected={tab === "bgg"} className={tabClass("bgg")} onClick={() => setTab("bgg")}>
          Search BoardGameGeek
        </button>
        <button role="tab" type="button" aria-selected={tab === "steam"} className={tabClass("steam")} onClick={() => setTab("steam")}>
          Search Steam
        </button>
        <button role="tab" type="button" aria-selected={tab === "manual"} className={tabClass("manual")} onClick={() => setTab("manual")}>
          Add manually
        </button>
      </div>

      {tab === "bgg" && <BggTab onDone={onDone} onManual={() => setTab("manual")} />}
      {tab === "steam" && <SteamTab onDone={onDone} onManual={() => setTab("manual")} />}
      {tab === "manual" && <ManualTab onDone={onDone} />}
    </div>
  );
}

function BggTab({ onDone, onManual }: { onDone: (gameId: number) => void; onManual: () => void }) {
  const mp = useModulePath();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const search = useBggSearch(q);
  const addBgg = useAddFromBgg();
  const unavailable = search.error instanceof ApiError && search.error.status === 503;

  return (
    <div role="tabpanel" aria-label="Search BoardGameGeek" className="space-y-3">
      <p className={hint}>BoardGameGeek lists board games. For a computer, web or other game, search Steam or add it by hand.</p>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setQ(text.trim());
        }}
      >
        <input
          aria-label="Search BoardGameGeek"
          placeholder="Name of the game"
          value={text}
          onChange={(e) => setText(e.target.value)}
          className={`${field} min-w-0 flex-1`}
        />
        <button type="submit" disabled={!text.trim()} className={primary}>
          Search
        </button>
      </form>
      {search.isFetching && <Spinner label="Searching BoardGameGeek" />}
      {unavailable && (
        <div role="alert" className="space-y-2 rounded-md bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          <p>{search.error?.message}</p>
          <button type="button" className={secondary} onClick={onManual}>
            Add the game manually
          </button>
        </div>
      )}
      {search.isError && !unavailable && <ErrorMessage error={search.error} />}
      {search.data && !search.isFetching && (
        <>
          {search.data.items.length === 0 ? (
            <p className={hint}>No games found for "{q}".</p>
          ) : (
            <ul aria-label="BoardGameGeek results" className="divide-y divide-slate-200 dark:divide-slate-800">
              {search.data.items.map((hit) => (
                <li key={hit.bgg_id} className="flex items-center gap-3 py-2">
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">
                      {hit.name}
                      {hit.year !== null && <span className="font-normal text-slate-500"> ({hit.year})</span>}
                    </p>
                    {hit.is_expansion && (
                      <span className="rounded bg-slate-100 px-1.5 text-xs dark:bg-slate-800">Expansion</span>
                    )}
                  </div>
                  {hit.already_added ? (
                    <span className="flex items-center gap-2 text-sm text-slate-500">
                      Already added
                      {hit.game_id !== null && (
                        <Link to={mp(`/${hit.game_id}`)} className="inline-flex min-h-11 items-center text-brand-600 hover:underline dark:text-brand-500">
                          Open
                        </Link>
                      )}
                    </span>
                  ) : (
                    <button
                      type="button"
                      disabled={addBgg.isPending}
                      aria-label={`Add ${hit.name}`}
                      className={secondary}
                      onClick={() => addBgg.mutate(hit.bgg_id, { onSuccess: (g) => onDone(g.id) })}
                    >
                      Add
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
          <BggAttribution />
        </>
      )}
      {addBgg.isError && <ErrorMessage error={addBgg.error} />}
      {!search.data && !unavailable && <BggAttribution />}
    </div>
  );
}

function SteamTab({ onDone, onManual }: { onDone: (gameId: number) => void; onManual: () => void }) {
  const mp = useModulePath();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const search = useSteamSearch(q);
  const addSteam = useAddFromSteam();
  const unavailable = search.error instanceof ApiError && search.error.status === 503;

  return (
    <div role="tabpanel" aria-label="Search Steam" className="space-y-3">
      <p className={hint}>Steam lists computer games. They are added as computer games; you can change the kind afterwards.</p>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setQ(text.trim());
        }}
      >
        <input
          aria-label="Search Steam"
          placeholder="Name of the game"
          value={text}
          onChange={(e) => setText(e.target.value)}
          className={`${field} min-w-0 flex-1`}
        />
        <button type="submit" disabled={!text.trim()} className={primary}>
          Search
        </button>
      </form>
      {search.isFetching && <Spinner label="Searching Steam" />}
      {unavailable && (
        <div role="alert" className="space-y-2 rounded-md bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          <p>{search.error?.message}</p>
          <button type="button" className={secondary} onClick={onManual}>
            Add the game manually
          </button>
        </div>
      )}
      {search.isError && !unavailable && <ErrorMessage error={search.error} />}
      {search.data && !search.isFetching && (
        <>
          {search.data.items.length === 0 ? (
            <p className={hint}>No games found for "{q}".</p>
          ) : (
            <ul aria-label="Steam results" className="divide-y divide-slate-200 dark:divide-slate-800">
              {search.data.items.map((hit) => (
                <li key={hit.app_id} className="flex items-center gap-3 py-2">
                  <p className="min-w-0 flex-1 truncate font-medium">{hit.name}</p>
                  {hit.already_added ? (
                    <span className="flex items-center gap-2 text-sm text-slate-500">
                      Already added
                      {hit.game_id !== null && (
                        <Link to={mp(`/${hit.game_id}`)} className="inline-flex min-h-11 items-center text-brand-600 hover:underline dark:text-brand-500">
                          Open
                        </Link>
                      )}
                    </span>
                  ) : (
                    <button
                      type="button"
                      disabled={addSteam.isPending}
                      aria-label={`Add ${hit.name}`}
                      className={secondary}
                      onClick={() => addSteam.mutate(hit.app_id, { onSuccess: (g) => onDone(g.id) })}
                    >
                      Add
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
          <SteamAttribution />
        </>
      )}
      {addSteam.isError && <ErrorMessage error={addSteam.error} />}
      {!search.data && !unavailable && <SteamAttribution />}
    </div>
  );
}

function ManualTab({ onDone }: { onDone: (gameId: number) => void }) {
  const create = useCreateGame();
  return (
    <div role="tabpanel" aria-label="Add manually">
      <GameForm
        submitLabel="Create game"
        pending={create.isPending}
        error={create.error}
        onSubmit={(body) => create.mutate(body, { onSuccess: (g) => onDone(g.id) })}
      />
    </div>
  );
}
