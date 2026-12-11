import { useId } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { DiscoverResults } from "./DiscoverResults";
import { useLikedCandidates } from "./api";

/** "Because you liked X": choose one of your library entries, list works similar to it. */
export function BecausePicker({
  entryId,
  onChange,
}: {
  entryId: number | null;
  onChange: (id: number | null) => void;
}) {
  const id = useId();
  const candidates = useLikedCandidates();

  if (candidates.isPending) return <Spinner label="Loading your library" />;
  if (candidates.isError) return <ErrorMessage error={candidates.error} />;
  const entries = candidates.data.items;
  if (entries.length === 0) {
    return <p className="text-slate-500">Add something to your library to get recommendations based on it.</p>;
  }
  const selected = entryId != null && entries.some((e) => e.id === entryId) ? entryId : entries[0]!.id;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={id} className="text-sm font-medium">
          Because you liked
        </label>
        <select
          id={id}
          value={selected}
          onChange={(e) => onChange(Number(e.target.value))}
          className="rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900"
        >
          {entries.map((e) => (
            <option key={e.id} value={e.id}>
              {e.media.title}
            </option>
          ))}
        </select>
      </div>
      <DiscoverResults params={{ kind: "because", entryId: selected }} label="Recommendations" />
    </div>
  );
}
