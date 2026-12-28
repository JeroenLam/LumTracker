import { useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { PageTitle } from "@/components/PageTitle";
import { Spinner } from "@/components/Spinner";
import { useModulePath } from "@/modules/useCurrentModule";
import { NotFoundPage } from "@/pages/NotFoundPage";
import {
  useCreatePlay,
  useCreatePlayer,
  useDeletePlay,
  useGame,
  useGames,
  useGroups,
  usePlay,
  usePlayers,
  useUpdatePlay,
  type Play,
  type Player,
  type PlayGroup,
} from "./api";
import { kindLabel } from "./kinds";
import { Swatch } from "./PlayersPage";
import {
  deriveWinners,
  emptyForm,
  fromPlay,
  inferGroup,
  playGroupId,
  rememberedGroup,
  rememberGroup,
  toPayload,
  validatePlay,
  type PlayForm,
  type Row,
} from "./playForm";
import { card, danger, field, hint, primary, secondary } from "./ui";

/** "Name (year), kind" as shown in the game select. */
function gameOptionLabel(g: { name: string; year: number | null; kind: string }): string {
  return `${g.name}${g.year ? ` (${g.year})` : ""} - ${kindLabel(g.kind)}`;
}

function GamePicker({ value, onChange }: { value: number | null; onChange: (id: number | null) => void }) {
  const [q, setQ] = useState("");
  const games = useGames({ q, sort: "name", limit: 50 });
  const selected = useGame(value ?? 0);
  const options = games.data?.items ?? [];
  const extra = selected.data && !options.some((g) => g.id === selected.data.id) ? selected.data : null;
  return (
    <div className="space-y-2">
      <label className="flex flex-col gap-1 text-sm">
        Search games
        <input
          type="search"
          placeholder="Type to filter the games"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className={field}
        />
      </label>
      <label className="flex flex-col gap-1 text-sm">
        Game
        <select
          value={value ?? ""}
          onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
          className={field}
        >
          <option value="">Choose a game</option>
          {extra && <option value={extra.id}>{gameOptionLabel(extra)}</option>}
          {options.map((g) => (
            <option key={g.id} value={g.id}>
              {gameOptionLabel(g)}
            </option>
          ))}
        </select>
      </label>
      {games.data && games.data.total === 0 && !q && (
        <p className={hint}>You have no games yet. Add one on the Games page first.</p>
      )}
    </div>
  );
}

/** The play's group; archived groups show only when the play is already in one. */
function GroupSelect({
  value,
  onChange,
  groups,
}: {
  value: number | null;
  onChange: (id: number | null) => void;
  groups: PlayGroup[];
}) {
  const options = groups.filter((g) => !g.archived || g.id === value);
  return (
    <label className="flex flex-col gap-1 text-sm">
      Group
      <select
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
        className={field}
      >
        <option value="">No group</option>
        {options.map((g) => (
          <option key={g.id} value={g.id}>
            {g.name}
            {g.archived ? " (archived)" : ""}
          </option>
        ))}
      </select>
    </label>
  );
}

function PlayerRows({
  form,
  setForm,
  players,
}: {
  form: PlayForm;
  setForm: (f: PlayForm) => void;
  players: Player[];
}) {
  const create = useCreatePlayer();
  const [name, setName] = useState("");
  const taken = new Set(form.rows.map((r) => r.playerId));
  const available = players.filter((p) => !taken.has(p.id) && !p.archived);
  const winners = form.cooperative ? null : deriveWinners(form.rows);
  const winnerNames = winners?.ids.map((id) => form.rows.find((r) => r.playerId === id)?.name).filter(Boolean);

  const add = (p: Player) =>
    setForm({ ...form, rows: [...form.rows, { playerId: p.id, name: p.name, score: "", rank: "", winner: false }] });
  const patch = (id: number, change: Partial<Row>) =>
    setForm({ ...form, rows: form.rows.map((r) => (r.playerId === id ? { ...r, ...change } : r)) });
  const label = "flex flex-col gap-1 text-xs text-slate-500";
  function createPlayer() {
    if (!name.trim() || create.isPending) return;
    create.mutate(
      { name: name.trim() },
      {
        onSuccess: (p) => {
          setName("");
          add(p);
        },
      },
    );
  }

  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium">Players</legend>
      {form.rows.length === 0 && <p className={hint}>No players yet. Add at least one below.</p>}
      <ul aria-label="Players in this play" className="space-y-2">
        {form.rows.map((r) => (
          <li key={r.playerId} className={`${card} space-y-2`}>
            <div className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate font-medium">{r.name}</span>
              <button
                type="button"
                className={secondary}
                aria-label={`Remove ${r.name}`}
                onClick={() => setForm({ ...form, rows: form.rows.filter((x) => x.playerId !== r.playerId) })}
              >
                Remove
              </button>
            </div>
            <div className="flex flex-wrap items-end gap-3">
              <label className={label}>
                Score
                <input
                  inputMode="decimal"
                  aria-label={`Score of ${r.name}`}
                  value={r.score}
                  onChange={(e) => patch(r.playerId, { score: e.target.value })}
                  className={`${field} w-24`}
                />
              </label>
              {!form.cooperative && (
                <>
                  <label className={label}>
                    Rank
                    <input
                      inputMode="numeric"
                      aria-label={`Rank of ${r.name}`}
                      value={r.rank}
                      onChange={(e) => patch(r.playerId, { rank: e.target.value })}
                      className={`${field} w-20`}
                    />
                  </label>
                  <label className="flex min-h-11 items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      className="size-5"
                      checked={r.winner}
                      aria-label={`${r.name} is a winner`}
                      onChange={(e) => patch(r.playerId, { winner: e.target.checked })}
                    />
                    Winner
                  </label>
                </>
              )}
            </div>
          </li>
        ))}
      </ul>

      {winners && form.rows.length > 0 && (
        <p aria-live="polite" className="text-sm">
          {winners.basis === "none"
            ? "No winner recorded. Mark a winner, or fill in ranks or scores."
            : `Winner: ${winnerNames?.join(", ")} (${
                winners.basis === "marked" ? "marked" : winners.basis === "rank" ? "best rank" : "highest score"
              })`}
        </p>
      )}

      {available.length > 0 && (
        <div className="space-y-1">
          <p className="text-sm text-slate-600 dark:text-slate-400">Add a player</p>
          <div className="flex flex-wrap gap-2">
            {available.map((p) => (
              <button key={p.id} type="button" onClick={() => add(p)} className={`${secondary} gap-2`} aria-label={`Add ${p.name}`}>
                <Swatch colour={p.colour} />
                {p.name}
                {p.is_me && <span className="text-xs text-slate-500">(me)</span>}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <input
          aria-label="New player name"
          placeholder="New player name"
          value={name}
          maxLength={128}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              createPlayer();
            }
          }}
          className={`${field} min-w-0 flex-1 sm:max-w-xs`}
        />
        <button
          type="button"
          className={secondary}
          disabled={!name.trim() || create.isPending}
          onClick={createPlayer}
        >
          Create player
        </button>
      </div>
      {create.isError && <ErrorMessage error={create.error} />}
    </fieldset>
  );
}

function PlayFormBody({
  initial,
  play,
  players,
  groups,
}: {
  initial: PlayForm;
  play?: Play;
  players: Player[];
  groups: PlayGroup[];
}) {
  const mp = useModulePath();
  const navigate = useNavigate();
  const [form, setForm] = useState(initial);
  const [problems, setProblems] = useState<string[]>([]);
  const create = useCreatePlay();
  const update = useUpdatePlay();
  const remove = useDeletePlay();
  const save = play ? update : create;
  const groupId = playGroupId(form, players);
  const inferred = form.groupEdited ? null : inferGroup(form.rows.map((r) => r.playerId), players);

  const done = (gameId: number | null) => void navigate(gameId ? mp(`/${gameId}`) : mp("/home"));

  function submit(e: FormEvent) {
    e.preventDefault();
    const errors = validatePlay(form);
    setProblems(errors);
    if (errors.length > 0) return;
    // group_id is always sent: the group shown, or null when cleared. The server never re-infers it.
    const body = toPayload({ ...form, groupId: playGroupId(form, players) });
    const saved = () => {
      rememberGroup(body.group_id ?? null);
      done(body.game_id);
    };
    if (play) update.mutate({ id: play.id, body }, { onSuccess: saved });
    else create.mutate(body, { onSuccess: saved });
  }

  return (
    <form onSubmit={submit} noValidate className="max-w-2xl space-y-5" aria-label={play ? "Edit play" : "Log a play"}>
      <GamePicker value={form.gameId} onChange={(gameId) => setForm({ ...form, gameId })} />
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1 text-sm">
          Played at
          <input
            type="datetime-local"
            value={form.playedAt}
            onChange={(e) => setForm({ ...form, playedAt: e.target.value })}
            className={field}
          />
        </label>
        <label className="flex flex-col gap-1 text-sm">
          Duration (minutes)
          <input
            inputMode="numeric"
            value={form.duration}
            onChange={(e) => setForm({ ...form, duration: e.target.value })}
            className={field}
          />
        </label>
        <div className="flex flex-col gap-1">
          <GroupSelect
            value={groupId}
            onChange={(next) => setForm({ ...form, groupId: next, groupEdited: true })}
            groups={groups}
          />
          <p className={hint}>A play gets a group when all its players share one tag.</p>
          {inferred && groupId === inferred.id && (
            <p role="status" className={hint}>
              Group inferred from the players: {inferred.name}. Change or clear it.
            </p>
          )}
        </div>
        <label className="flex flex-col gap-1 text-sm sm:col-span-2">
          Location
          <input
            value={form.location}
            maxLength={256}
            onChange={(e) => setForm({ ...form, location: e.target.value })}
            className={field}
          />
        </label>
      </div>

      <label className="flex min-h-11 items-center gap-3 text-sm">
        <input
          type="checkbox"
          className="size-5"
          checked={form.cooperative}
          onChange={(e) => setForm({ ...form, cooperative: e.target.checked })}
        />
        Cooperative game (everyone wins or loses together)
      </label>
      {form.cooperative && (
        <fieldset className="flex flex-wrap items-center gap-3">
          <legend className="mb-1 text-sm font-medium">Outcome</legend>
          {[
            [true, "Won"],
            [false, "Lost"],
          ].map(([v, text]) => (
            <label
              key={String(v)}
              className={`flex min-h-11 min-w-24 cursor-pointer items-center justify-center rounded-md border px-4 text-sm font-medium ${
                form.won === v
                  ? "border-brand-600 bg-brand-600 text-white"
                  : "border-slate-300 dark:border-slate-700"
              }`}
            >
              <input
                type="radio"
                name="outcome"
                className="sr-only"
                checked={form.won === v}
                onChange={() => setForm({ ...form, won: v as boolean })}
              />
              {text as string}
            </label>
          ))}
        </fieldset>
      )}

      <PlayerRows form={form} setForm={setForm} players={players} />

      <label className="flex flex-col gap-1 text-sm">
        Notes
        <textarea
          rows={3}
          value={form.notes}
          onChange={(e) => setForm({ ...form, notes: e.target.value })}
          className={field}
        />
      </label>

      {problems.length > 0 && (
        <ul role="alert" className="list-disc rounded-md bg-red-50 py-2 pl-7 pr-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      {save.isError && <ErrorMessage error={save.error} />}
      {remove.isError && <ErrorMessage error={remove.error} />}

      <div className="flex flex-wrap gap-2">
        <button type="submit" className={primary} disabled={save.isPending}>
          Save play
        </button>
        <button type="button" className={secondary} onClick={() => void navigate(-1)}>
          Cancel
        </button>
        {play && (
          <button
            type="button"
            className={`${danger} sm:ml-auto`}
            disabled={remove.isPending}
            onClick={() => {
              if (window.confirm(`Delete this play of ${play.game_name}? Its results are removed too.`)) {
                remove.mutate(play.id, { onSuccess: () => done(play.game_id) });
              }
            }}
          >
            Delete play
          </button>
        )}
      </div>
    </form>
  );
}

/** Log a new play (`/plays/new`, optionally `?game=` and `?player=`) or edit one (`/plays/:id/edit`). */
export function PlayFormPage() {
  const params = useParams();
  const [search] = useSearchParams();
  const editing = params.id !== undefined;
  const id = Number(params.id);
  const play = usePlay(editing ? id : 0);
  const players = usePlayers("include");
  const groups = useGroups("include");

  if (editing && (!Number.isInteger(id) || id < 1)) return <NotFoundPage />;
  if (editing && play.isError) {
    return play.error instanceof ApiError && play.error.status === 404 ? <NotFoundPage /> : <ErrorMessage error={play.error} />;
  }
  if (players.isError) return <ErrorMessage error={players.error} />;
  if (groups.isError) return <ErrorMessage error={groups.error} />;
  if (players.isPending || groups.isPending || (editing && play.isPending)) return <Spinner label="Loading" />;

  let initial: PlayForm;
  if (play.data) {
    initial = fromPlay(play.data);
  } else {
    // The group of the last saved play, when it still exists and is not archived.
    const last = rememberedGroup();
    const active = (groups.data ?? []).filter((g) => !g.archived);
    initial = emptyForm(last != null && active.some((g) => g.id === last) ? last : null);
    const game = Number(search.get("game"));
    if (Number.isInteger(game) && game > 0) initial.gameId = game;
    const wanted = Number(search.get("player"));
    const rows = players.data
      .filter((p) => p.is_me || p.id === wanted)
      .map((p) => ({ playerId: p.id, name: p.name, score: "", rank: "", winner: false }));
    initial.rows = rows;
  }

  return (
    <section className="space-y-4">
      <PageTitle>{editing ? "Edit play" : "Log a play"}</PageTitle>
      <PlayFormBody
        key={play.data?.id ?? "new"}
        initial={initial}
        play={play.data}
        players={players.data}
        groups={groups.data ?? []}
      />
    </section>
  );
}
