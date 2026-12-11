import { useState, type FormEvent } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import type { Connector, ConfigField, Instance, InstanceCreate } from "./api";
import { buildConfig, DIRECTION_LABELS, POLICY_LABELS, type Direction, type Policy, type Values } from "./labels";

const input =
  "w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900";

function initialValues(fields: ConfigField[], existing?: Instance): Values {
  const out: Values = {};
  for (const f of fields) {
    const current = existing?.config[f.name];
    const base = current ?? f.default ?? (f.type === "boolean" ? false : "");
    out[f.name] = f.secret ? "" : typeof base === "boolean" ? base : String(base);
  }
  return out;
}

interface Props {
  connectors: Connector[];
  /** When set, the form edits this instance (connector type is fixed). */
  existing?: Instance;
  pending: boolean;
  error: unknown;
  onSubmit: (body: InstanceCreate) => void;
  onCancel: () => void;
}

/** Add/edit form generated from the connector's config schema. */
export function InstanceForm({ connectors, existing, pending, error, onSubmit, onCancel }: Props) {
  const [connectorId, setConnectorId] = useState(existing?.integration_id ?? connectors[0]?.id ?? "");
  const connector = connectors.find((c) => c.id === connectorId);
  const fields = connector?.fields ?? [];
  const caps = connector?.capabilities;
  const [name, setName] = useState(existing?.name ?? "");
  const [values, setValues] = useState<Values>(() => initialValues(fields, existing));
  const [direction, setDirection] = useState<Direction>(existing?.direction ?? "in");
  const [policy, setPolicy] = useState<Policy>(existing?.conflict_policy ?? "lumtracker_wins");
  const [interval, setInterval] = useState(existing?.interval_minutes?.toString() ?? "60");

  const directions = (Object.keys(DIRECTION_LABELS) as Direction[]).filter(
    (d) => (d !== "in" || caps?.supports_in) && (d !== "out" || caps?.supports_out) && (d !== "both" || (caps?.supports_in && caps?.supports_out)),
  );
  const effectiveDirection = directions.includes(direction) ? direction : (directions[0] ?? "in");

  function pickConnector(id: string) {
    setConnectorId(id);
    setValues(initialValues(connectors.find((c) => c.id === id)?.fields ?? []));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    onSubmit({
      integration_id: connectorId,
      enabled: existing?.enabled ?? true,
      name: name.trim(),
      config: buildConfig(fields, values),
      direction: effectiveDirection,
      conflict_policy: policy,
      interval_minutes: interval.trim() === "" ? null : Number(interval),
    });
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded-lg border border-slate-200 p-4 dark:border-slate-800">
      <h2 className="text-lg font-semibold">{existing ? `Edit ${existing.name}` : "Add integration"}</h2>
      {!existing && (
        <label className="block text-sm">
          Integration
          <select value={connectorId} onChange={(e) => pickConnector(e.target.value)} className={input}>
            {connectors.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {connector && <p className="text-sm text-slate-600 dark:text-slate-400">{connector.description}</p>}
      <label className="block text-sm">
        Name
        <input required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} className={input} />
      </label>

      {fields.map((f) => {
        const id = `field-${f.name}`;
        const v = values[f.name];
        const set = (value: string | boolean) => setValues((s) => ({ ...s, [f.name]: value }));
        if (f.type === "boolean") {
          return (
            <label key={f.name} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={Boolean(v)} onChange={(e) => set(e.target.checked)} />
              {f.label}
            </label>
          );
        }
        const keep = f.secret && existing?.secrets_set[f.name];
        return (
          <div key={f.name} className="text-sm">
            <label htmlFor={id}>{f.label}</label>
            {f.type === "select" ? (
              <select id={id} value={String(v)} onChange={(e) => set(e.target.value)} className={input}>
                {f.choices?.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            ) : (
              <input
                id={id}
                type={f.secret ? "password" : f.type === "integer" || f.type === "number" ? "number" : f.format === "uri" ? "url" : "text"}
                autoComplete={f.secret ? "new-password" : "off"}
                required={f.required && !keep}
                min={f.minimum ?? undefined}
                max={f.maximum ?? undefined}
                placeholder={keep ? "Leave blank to keep the current value" : undefined}
                value={String(v)}
                onChange={(e) => set(e.target.value)}
                className={input}
              />
            )}
            {f.description && <p className="mt-0.5 text-xs text-slate-500">{f.description}</p>}
          </div>
        );
      })}

      <div className="grid gap-3 sm:grid-cols-3">
        <label className="block text-sm">
          Direction
          <select value={effectiveDirection} onChange={(e) => setDirection(e.target.value as Direction)} className={input}>
            {directions.map((d) => (
              <option key={d} value={d}>
                {DIRECTION_LABELS[d]}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm">
          Conflict policy
          <select value={policy} onChange={(e) => setPolicy(e.target.value as Policy)} className={input}>
            {(Object.keys(POLICY_LABELS) as Policy[]).map((p) => (
              <option key={p} value={p}>
                {POLICY_LABELS[p]}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm">
          Sync every (minutes)
          <input
            type="number"
            min={5}
            placeholder="Manual only"
            value={interval}
            onChange={(e) => setInterval(e.target.value)}
            className={input}
          />
        </label>
      </div>

      {error != null && <ErrorMessage error={error} />}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={pending || !connector}
          className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60"
        >
          {existing ? "Save changes" : "Add integration"}
        </button>
        <button type="button" onClick={onCancel} className="rounded-md px-3 py-1.5 text-sm hover:bg-slate-100 dark:hover:bg-slate-800">
          Cancel
        </button>
      </div>
    </form>
  );
}
