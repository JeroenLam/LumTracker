import { useState, type FormEvent } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { useCreateRule } from "./api";

/** New rule: for every item you watch, or for one library item by id. Always created off. */
export function RuleForm({ onDone }: { onDone: () => void }) {
  const create = useCreateRule();
  const [scope, setScope] = useState<"all" | "item">("all");
  const [mediaId, setMediaId] = useState("");
  const [notify, setNotify] = useState(true);
  const [search, setSearch] = useState(true);

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate(
      { media_id: scope === "item" ? Number(mediaId) : null, notify, search, enabled: false },
      { onSuccess: onDone },
    );
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded-lg border border-slate-200 p-4 dark:border-slate-800">
      <label className="block text-sm">
        Applies to
        <select
          className="ml-2 rounded-md border border-slate-300 bg-transparent px-2 py-1 dark:border-slate-700"
          value={scope}
          onChange={(e) => setScope(e.target.value as "all" | "item")}
        >
          <option value="all">Every item I am watching</option>
          <option value="item">One library item</option>
        </select>
      </label>
      {scope === "item" && (
        <label className="block text-sm">
          Media id
          <input
            type="number"
            min={1}
            required
            value={mediaId}
            onChange={(e) => setMediaId(e.target.value)}
            className="ml-2 w-28 rounded-md border border-slate-300 bg-transparent px-2 py-1 dark:border-slate-700"
          />
        </label>
      )}
      <div className="flex gap-4 text-sm">
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} />
          Notify me
        </label>
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={search} onChange={(e) => setSearch(e.target.checked)} />
          Ask Sonarr/Radarr to search
        </label>
      </div>
      <p className="text-sm text-slate-500">New rules start switched off.</p>
      {create.error && <ErrorMessage error={create.error} />}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={create.isPending}
          className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60"
        >
          Create rule
        </button>
        <button type="button" onClick={onDone} className="rounded-md border border-slate-300 px-3 py-1.5 text-sm dark:border-slate-700">
          Cancel
        </button>
      </div>
    </form>
  );
}
