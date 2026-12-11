import { Fragment, useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import {
  useDeleteInstance,
  useLogs,
  useRotateWebhookSecret,
  useRunInstance,
  useTestInstance,
  useUpdateInstance,
  type Instance,
} from "./api";
import { DIRECTION_LABELS, POLICY_LABELS } from "./labels";

const btn =
  "rounded-md border border-slate-300 px-2.5 py-1 text-sm hover:bg-slate-100 disabled:opacity-60 dark:border-slate-700 dark:hover:bg-slate-800";

const STATUS_STYLE: Record<string, string> = {
  success: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
  partial: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
  failed: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300",
  running: "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300",
};

export function StatusBadge({ status }: { status: string | null | undefined }) {
  const label = status ?? "never run";
  return (
    <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${STATUS_STYLE[label] ?? "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"}`}>
      {label}
    </span>
  );
}

function when(iso: string | null | undefined) {
  return iso ? new Date(iso).toLocaleString() : "never";
}

function LogList({ instance }: { instance: Instance }) {
  const logs = useLogs(instance.id, true, instance.running);
  if (logs.isPending) return <p className="text-sm text-slate-500">Loading log…</p>;
  if (logs.isError) return <ErrorMessage error={logs.error} />;
  if (logs.data.length === 0) return <p className="text-sm text-slate-500">No runs yet.</p>;
  return (
    <ul aria-label={`Sync log of ${instance.name}`} className="space-y-2 text-sm">
      {logs.data.map((log) => (
        <li key={log.id} className="rounded-md bg-slate-50 p-2 dark:bg-slate-900">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={log.status} />
            <span>{when(log.started_at)}</span>
            <span className="text-slate-500">
              {log.trigger}, {log.direction}
            </span>
          </div>
          {log.summary && <p className="text-slate-600 dark:text-slate-400">{log.summary}</p>}
          {log.error && <p className="text-red-700 dark:text-red-300">{log.error}</p>}
          {log.item_errors.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-red-700 dark:text-red-300">
              {log.item_errors.map((e, i) => (
                <li key={i}>
                  {e.item}: {e.message}
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  );
}

interface Props {
  instance: Instance;
  onEdit: () => void;
  /** Called with the new secret after the webhook secret was created or rotated. */
  onWebhookSecret: (instance: Instance) => void;
}

/** One configured integration: status, actions, and its sync log. */
export function InstanceCard({ instance, onEdit, onWebhookSecret }: Props) {
  const [showLog, setShowLog] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const test = useTestInstance();
  const run = useRunInstance();
  const update = useUpdateInstance();
  const del = useDeleteInstance();
  const rotate = useRotateWebhookSecret();
  const status = instance.running ? "running" : instance.last_status;

  return (
    <li className="space-y-2 rounded-lg border border-slate-200 p-4 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold">{instance.name}</h3>
        <span className="text-sm text-slate-500">{instance.integration_name ?? instance.integration_id}</span>
        <StatusBadge status={status} />
        {!instance.enabled && <span className="text-xs text-slate-500">disabled</span>}
      </div>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        {DIRECTION_LABELS[instance.direction]} · {POLICY_LABELS[instance.conflict_policy]} ·{" "}
        {instance.interval_minutes ? `every ${instance.interval_minutes} min` : "manual only"}
      </p>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Last run: {when(instance.last_finished_at)}
        {instance.last_summary ? ` — ${instance.last_summary}` : ""}
      </p>
      {instance.last_error && (
        <p className="text-sm text-red-700 dark:text-red-300">{instance.last_error}</p>
      )}
      {instance.webhook_enabled && (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Webhook: <code>{instance.webhook_path}</code>
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        <button type="button" className={btn} onClick={() => run.mutate(instance.id)} disabled={run.isPending || !instance.enabled || instance.running}>
          Run now
        </button>
        <button type="button" className={btn} onClick={() => test.mutate(instance.id)} disabled={test.isPending}>
          Test connection
        </button>
        <button type="button" className={btn} onClick={() => setShowLog((s) => !s)} aria-expanded={showLog}>
          {showLog ? "Hide log" : "View log"}
        </button>
        <button type="button" className={btn} onClick={onEdit}>
          Edit
        </button>
        <button
          type="button"
          className={btn}
          disabled={update.isPending}
          onClick={() => update.mutate({ id: instance.id, body: { enabled: !instance.enabled } })}
        >
          {instance.enabled ? "Disable" : "Enable"}
        </button>
        {instance.webhook_path !== null && (
          <button
            type="button"
            className={btn}
            disabled={rotate.isPending}
            onClick={() => rotate.mutate(instance.id, { onSuccess: onWebhookSecret })}
          >
            New webhook secret
          </button>
        )}
        {confirming ? (
          <>
            <button
              type="button"
              className={`${btn} border-red-400 text-red-700 dark:text-red-300`}
              onClick={() => del.mutate(instance.id)}
              disabled={del.isPending}
            >
              Confirm delete
            </button>
            <button type="button" className={btn} onClick={() => setConfirming(false)}>
              Keep
            </button>
          </>
        ) : (
          <button type="button" className={btn} onClick={() => setConfirming(true)}>
            Delete
          </button>
        )}
      </div>

      {test.data && (
        <p role="status" className={test.data.ok ? "text-sm text-emerald-700 dark:text-emerald-300" : "text-sm text-red-700 dark:text-red-300"}>
          {test.data.ok ? "Connection OK" : "Connection failed"}: {test.data.message}
        </p>
      )}
      {test.data && Object.keys(test.data.details).length > 0 && (
        <dl aria-label="Connection details" className="grid grid-cols-[max-content_1fr] gap-x-3 text-xs text-slate-600 dark:text-slate-400">
          {Object.entries(test.data.details).map(([key, value]) => (
            <Fragment key={key}>
              <dt className="font-medium">{key.replace(/_/g, " ")}</dt>
              <dd className="break-words">{value}</dd>
            </Fragment>
          ))}
        </dl>
      )}
      {[test, run, update, del, rotate].map((m, i) => (m.isError ? <ErrorMessage key={i} error={m.error} /> : null))}
      {showLog && <LogList instance={instance} />}
    </li>
  );
}
