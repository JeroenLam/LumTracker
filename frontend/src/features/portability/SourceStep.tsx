import { useId, useState } from "react";
import { SOURCES, sourceOption, type SourceChoice } from "./sources";
import type { ImportInput } from "./api";
import { BggImport } from "./BggImport";

/** Step 1: what to import, and from where. */
export function SourceStep({
  busy,
  onPreview,
  onBggStarted,
}: {
  busy: boolean;
  onPreview: (input: ImportInput) => void;
  /** The BoardGameGeek import has its own preview; it hands over the started job. */
  onBggStarted: (jobId: string) => void;
}) {
  const [choice, setChoice] = useState<SourceChoice>("mal");
  const [file, setFile] = useState<File | null>(null);
  const [username, setUsername] = useState("");
  const fileId = useId();
  const nameId = useId();
  const option = sourceOption(choice);
  const ready = option.input === "file" ? file !== null : username.trim() !== "";
  const own = option.input === "bgg";

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (option.input === "file" && file) onPreview({ kind: "file", source: option.source, file });
    if (option.input === "username") onPreview({ kind: "username", source: "anilist", username: username.trim() });
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <fieldset>
        <legend className="text-sm font-medium">Where is your list coming from?</legend>
        <div className="mt-2 space-y-2">
          {SOURCES.map((s) => (
            <label key={s.id} className="flex items-start gap-2 text-sm">
              <input
                type="radio"
                name="source"
                value={s.id}
                checked={choice === s.id}
                onChange={() => setChoice(s.id)}
                className="mt-1"
              />
              <span>{s.label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <p className="text-sm text-slate-600 dark:text-slate-400">{option.hint}</p>
      {own ? (
        <BggImport onStarted={onBggStarted} />
      ) : option.input === "file" ? (
        <div>
          <label htmlFor={fileId} className="block text-sm font-medium">
            File
          </label>
          <input
            id={fileId}
            type="file"
            accept={option.accept}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="mt-1 block text-sm"
          />
        </div>
      ) : (
        <div>
          <label htmlFor={nameId} className="block text-sm font-medium">
            AniList username
          </label>
          <input
            id={nameId}
            type="text"
            value={username}
            maxLength={64}
            autoComplete="off"
            onChange={(e) => setUsername(e.target.value)}
            className="mt-1 rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900"
          />
        </div>
      )}
      {!own && (
      <button
        type="submit"
        disabled={!ready || busy}
        className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
      >
        {busy ? "Checking..." : "Preview import"}
      </button>
      )}
    </form>
  );
}
