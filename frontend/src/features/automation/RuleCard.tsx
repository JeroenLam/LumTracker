import { useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { useDeleteRule, useUpdateRule, type Rule } from "./api";

const btn =
  "rounded-md border border-slate-300 px-2.5 py-1 text-sm hover:bg-slate-100 disabled:opacity-60 dark:border-slate-700 dark:hover:bg-slate-800";

function actions(rule: Rule) {
  return [rule.notify && "Notify", rule.search && "Search in Sonarr/Radarr"].filter(Boolean).join(" + ");
}

/** One rule: scope, actions, outcome counters and the enable/delete controls. */
export function RuleCard({ rule }: { rule: Rule }) {
  const update = useUpdateRule();
  const remove = useDeleteRule();
  const [confirming, setConfirming] = useState(false);
  const error = update.error ?? remove.error;

  return (
    <li className="space-y-2 rounded-lg border border-slate-200 p-4 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-medium">{rule.name}</h2>
        <span
          className={`rounded px-1.5 py-0.5 text-xs font-medium ${
            rule.enabled
              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
              : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
          }`}
        >
          {rule.enabled ? "On" : "Off"}
        </span>
        <div className="ml-auto flex gap-2">
          <button
            type="button"
            className={btn}
            disabled={update.isPending}
            aria-label={`${rule.enabled ? "Disable" : "Enable"} ${rule.name}`}
            onClick={() => update.mutate({ id: rule.id, body: { enabled: !rule.enabled } })}
          >
            {rule.enabled ? "Disable" : "Enable"}
          </button>
          {confirming ? (
            <button
              type="button"
              className={btn}
              disabled={remove.isPending}
              onClick={() => remove.mutate(rule.id)}
            >
              Confirm delete
            </button>
          ) : (
            <button type="button" className={btn} aria-label={`Delete ${rule.name}`} onClick={() => setConfirming(true)}>
              Delete
            </button>
          )}
        </div>
      </div>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        {rule.media_id === null ? "Every item you are watching" : `Only ${rule.media_title ?? "one item"}`}
        {" · "}
        {actions(rule) || "No actions selected"}
      </p>
      <fieldset className="flex gap-4 text-sm">
        <legend className="sr-only">Actions of {rule.name}</legend>
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={rule.notify}
            onChange={(e) => update.mutate({ id: rule.id, body: { notify: e.target.checked } })}
          />
          Notify
        </label>
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={rule.search}
            onChange={(e) => update.mutate({ id: rule.id, body: { search: e.target.checked } })}
          />
          Search
        </label>
      </fieldset>
      <p className="text-sm text-slate-500">
        {rule.runs_ok} succeeded, {rule.runs_failed} failed
        {rule.last_run_at ? `, last ${new Date(rule.last_run_at).toLocaleString()}` : ", never ran"}
      </p>
      {rule.last_error && <p className="text-sm text-red-700 dark:text-red-300">{rule.last_error}</p>}
      {error && <ErrorMessage error={error} />}
    </li>
  );
}
