import { useId, useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import {
  useBggCommit,
  useBggPreview,
  useBggStatus,
  type BggPreview,
  type BggRequest,
} from "./api";

const DOCS =
  "https://github.com/JeroenLam/LumTracker/blob/main/docs/providers/bgg.md";

type Policy = BggRequest["on_conflict"];

const POLICIES: readonly { id: Policy; label: string; hint: string }[] = [
  {
    id: "skip",
    label: "Skip",
    hint: "Keep games and plays that are already in Games.",
  },
  {
    id: "merge",
    label: "Merge",
    hint: "Fill in what is missing (image, year, duration, notes, scores).",
  },
  {
    id: "overwrite",
    label: "Overwrite",
    hint: "Replace them with the BoardGameGeek values.",
  },
];

function Count({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border border-slate-200 px-3 py-2 dark:border-slate-800">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-xl font-semibold">{value}</dd>
    </div>
  );
}

const field =
  "mt-1 rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900";
const primary =
  "rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500";
const secondary =
  "rounded-md border border-slate-300 px-3 py-1.5 text-sm dark:border-slate-700";

/** The BoardGameGeek source: username form, dry-run review (with the "me" name mapping), start. */
export function BggImport({
  onStarted,
}: {
  onStarted: (jobId: string) => void;
}) {
  const status = useBggStatus();
  const preview = useBggPreview();
  const commit = useBggCommit();
  const [username, setUsername] = useState("");
  const [collection, setCollection] = useState(true);
  const [plays, setPlays] = useState(true);
  const [details, setDetails] = useState(false);
  const [meNames, setMeNames] = useState("");
  const [policy, setPolicy] = useState<Policy>("skip");
  const [result, setResult] = useState<BggPreview | null>(null);
  const nameId = useId();
  const meId = useId();

  const names = meNames
    .split(",")
    .map((n) => n.trim())
    .filter(Boolean);
  const request = (): BggRequest => ({
    username: username.trim(),
    me_names: names,
    import_collection: collection,
    import_plays: plays,
    fetch_details: details,
    on_conflict: policy,
  });

  if (status.isLoading)
    return (
      <p className="text-sm text-slate-500">Checking BoardGameGeek access...</p>
    );
  if (status.data && !status.data.configured) {
    return (
      <p
        role="status"
        className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-200"
      >
        This server has no BoardGameGeek token, so BoardGameGeek cannot be
        imported. Ask the administrator to set one; see{" "}
        <a href={DOCS} target="_blank" rel="noreferrer" className="underline">
          the BoardGameGeek setup
        </a>
        . Adding games by hand keeps working.
      </p>
    );
  }

  const credit = (
    <p className="text-xs text-slate-500">
      Data from{" "}
      <a
        href="https://boardgamegeek.com"
        target="_blank"
        rel="noreferrer"
        className="underline"
      >
        Powered by BoardGameGeek
      </a>
      . Reading a large play history takes a while (BoardGameGeek allows one
      request per second).
    </p>
  );

  if (result === null) {
    return (
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          preview.mutate(request(), {
            onSuccess: (r) => {
              setResult(r);
              if (meNames === "") setMeNames(username.trim());
            },
          });
        }}
      >
        <div>
          <label htmlFor={nameId} className="block text-sm font-medium">
            BoardGameGeek username
          </label>
          <input
            id={nameId}
            type="text"
            value={username}
            maxLength={64}
            autoComplete="off"
            onChange={(e) => setUsername(e.target.value)}
            className={field}
          />
        </div>
        <div className="space-y-1 text-sm">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={collection}
              onChange={(e) => setCollection(e.target.checked)}
            />
            Owned games (collection)
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={plays}
              onChange={(e) => setPlays(e.target.checked)}
            />
            Logged plays
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={details}
              onChange={(e) => setDetails(e.target.checked)}
            />
            Fetch details of new games (image, year, players; slower)
          </label>
        </div>
        {credit}
        <button
          type="submit"
          disabled={
            username.trim() === "" ||
            (!collection && !plays) ||
            preview.isPending
          }
          className={primary}
        >
          {preview.isPending
            ? "Reading BoardGameGeek..."
            : "Preview BoardGameGeek import"}
        </button>
        {preview.isError && <ErrorMessage error={preview.error} />}
      </form>
    );
  }

  return (
    <div className="space-y-4">
      <dl
        aria-label="BoardGameGeek preview"
        className="grid grid-cols-2 gap-2 sm:grid-cols-4"
      >
        <Count label="Games to add" value={result.games_to_create} />
        <Count label="Games already here" value={result.games_existing} />
        <Count label="Plays to add" value={result.plays_to_create} />
        <Count label="Plays already here" value={result.plays_existing} />
      </dl>
      <div>
        <p className="text-sm font-medium">
          New players ({result.players_to_create.length})
        </p>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          {result.players_to_create.length > 0
            ? result.players_to_create.join(", ")
            : "none"}
          {result.players_existing > 0
            ? `; ${result.players_existing} already exist`
            : ""}
        </p>
      </div>
      <div>
        <label htmlFor={meId} className="block text-sm font-medium">
          Your names on BoardGameGeek
        </label>
        <input
          id={meId}
          type="text"
          value={meNames}
          onChange={(e) => setMeNames(e.target.value)}
          className={`${field} w-full max-w-md`}
        />
        <p className="mt-1 text-xs text-slate-500">
          Comma separated. Players with these names or BoardGameGeek usernames
          become you.
          {result.me_matches.length > 0 &&
            ` Matched: ${result.me_matches.join(", ")}.`}
        </p>
        {result.unknown_me_names.length > 0 && (
          <p
            role="status"
            className="mt-1 text-sm text-amber-700 dark:text-amber-300"
          >
            Not found in any play: {result.unknown_me_names.join(", ")}.
          </p>
        )}
        <button
          type="button"
          disabled={preview.isPending}
          onClick={() => preview.mutate(request(), { onSuccess: setResult })}
          className={`${secondary} mt-2`}
        >
          {preview.isPending ? "Updating..." : "Update preview"}
        </button>
      </div>
      {result.truncated && (
        <p role="status" className="text-sm text-amber-700 dark:text-amber-300">
          The history is longer than the import limit; only the first part is
          imported.
        </p>
      )}
      {result.rejected.length > 0 && (
        <details className="rounded-md border border-slate-200 dark:border-slate-800">
          <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
            Plays that cannot be imported ({result.rejected.length})
          </summary>
          <ul className="border-t border-slate-200 px-3 py-2 text-sm dark:border-slate-800">
            {result.rejected.map((r, i) => (
              <li key={i}>
                Play {r.play_id ?? "?"}: {r.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
      {result.warnings.length > 0 && (
        <details className="rounded-md border border-slate-200 dark:border-slate-800">
          <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
            Warnings ({result.warnings.length})
          </summary>
          <ul className="list-disc border-t border-slate-200 py-2 pl-8 pr-3 text-sm dark:border-slate-800">
            {result.warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </details>
      )}
      <fieldset>
        <legend className="text-sm font-medium">
          Games and plays that are already here
        </legend>
        <div className="mt-2 space-y-2">
          {POLICIES.map((o) => (
            <label key={o.id} className="flex items-start gap-2 text-sm">
              <input
                type="radio"
                name="bgg_on_conflict"
                checked={policy === o.id}
                onChange={() => setPolicy(o.id)}
                className="mt-1"
              />
              <span>
                {o.label}
                <span className="block text-xs text-slate-500">{o.hint}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {credit}
      <div className="flex gap-2">
        <button
          type="button"
          className={secondary}
          onClick={() => setResult(null)}
        >
          Back
        </button>
        <button
          type="button"
          disabled={
            commit.isPending ||
            result.games_to_create +
              result.plays_to_create +
              result.games_existing +
              result.plays_existing ===
              0
          }
          className={primary}
          onClick={() =>
            commit.mutate(request(), { onSuccess: (job) => onStarted(job.id) })
          }
        >
          {commit.isPending ? "Starting..." : "Start import"}
        </button>
      </div>
      {(commit.isError || preview.isError) && (
        <ErrorMessage error={commit.error ?? preview.error} />
      )}
    </div>
  );
}
