import type { ConfigField } from "./api";

export type Direction = "in" | "out" | "both";
export type Policy = "lumtracker_wins" | "remote_wins" | "newest_wins";
export type Values = Record<string, string | boolean>;

export const DIRECTION_LABELS: Record<Direction, string> = {
  in: "Import (remote to LumTracker)",
  out: "Export (LumTracker to remote)",
  both: "Both ways",
};
export const POLICY_LABELS: Record<Policy, string> = {
  lumtracker_wins: "LumTracker wins",
  remote_wins: "Remote wins",
  newest_wins: "Newest change wins",
};

/** Turn the form state into the `config` object; blank optional values are left out. */
export function buildConfig(fields: ConfigField[], values: Values): Record<string, unknown> {
  const config: Record<string, unknown> = {};
  for (const f of fields) {
    const v = values[f.name];
    if (f.type === "boolean") config[f.name] = Boolean(v);
    else if (v === "" || v === undefined) continue;
    else if (f.type === "integer" || f.type === "number") config[f.name] = Number(v);
    else config[f.name] = v;
  }
  return config;
}

