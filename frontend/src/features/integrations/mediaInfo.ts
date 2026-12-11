import type { MediaIntegration } from "./api";

/** Only web links are rendered as links: a connector must never be able to inject `javascript:`. */
export function safeUrl(url: string): string | null {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.toString() : null;
  } catch {
    return null;
  }
}

/** "3 available, 1 downloading" from per-unit states. */
export function summariseUnits(units: MediaIntegration["units"]): string {
  const counts = new Map<string, number>();
  for (const u of units) counts.set(u.state, (counts.get(u.state) ?? 0) + 1);
  return [...counts].map(([state, n]) => `${n} ${state}`).join(", ");
}
