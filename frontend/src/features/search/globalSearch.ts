import { useQueries } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { mediaType } from "@/config/mediaTypes";
import { entryMeta } from "@/features/library/meta";
import { MODULES, type ModuleId } from "@/modules/registry";
import type { ModuleState } from "@/modules/useModules";

/** One hit in the global search: where it is, what it is and the page it opens. */
export interface GlobalHit {
  key: string;
  title: string;
  detail: string;
  to: string;
}

/** Hits of one module, in the order the modules are listed. */
export interface ModuleHits {
  module: ModuleState;
  hits: GlobalHit[];
  pending: boolean;
  error: unknown;
}

/** Fewer characters than this do not search (a single letter matches almost everything). */
export const GLOBAL_SEARCH_MIN = 2;

/** Hits asked of each source; the dropdown is a quick jump, not the full results page. */
const PER_SOURCE = 6;

/**
 * Media hits of a Watch or Read search: the user's own library titles first (they are there even
 * when the providers are down), then provider results that are not in the library yet. A library
 * title opens its page; a provider title opens its media page when LumTracker has the work, else
 * the module's search for it, where it can be added.
 */
async function mediaHits(moduleId: ModuleId, q: string, signal?: AbortSignal): Promise<GlobalHit[]> {
  const base = MODULES.find((m) => m.id === moduleId)!.basePath;
  const [library, found] = await Promise.all([
    api.GET("/api/library", { params: { query: { module: moduleId, q, limit: PER_SOURCE } }, signal }).then((r) => unwrap(r)),
    api.GET("/api/search", { params: { query: { q, module: moduleId } }, signal }).then((r) => unwrap(r)),
  ]);
  const inLibrary = library.items.map((e) => ({
    key: `library:${e.media.id}`,
    title: e.media.title,
    detail: entryMeta(e),
    to: `${base}/media/${e.media.id}`,
  }));
  const owned = new Set(library.items.map((e) => e.media.id));
  const providers = found.results
    .filter((r) => !r.in_library && !(r.media_id != null && owned.has(r.media_id)))
    .slice(0, PER_SOURCE)
    .map((r) => ({
      key: `provider:${r.media_type}:${r.media_id ?? r.title}:${r.sources[0]?.external_id ?? ""}`,
      title: r.title,
      detail: [mediaType(r.media_type).label, r.year?.toString()].filter(Boolean).join(" · "),
      // LumTracker already has the work (not in the library): its page; else the search to add it.
      to: r.media_id != null ? `${base}/media/${r.media_id}` : `${base}/search?q=${encodeURIComponent(q)}`,
    }));
  return [...inLibrary, ...providers].slice(0, PER_SOURCE * 2);
}

/** Board games and players whose name matches: the games list (`q`) and the players list. */
async function gameHits(q: string, signal?: AbortSignal): Promise<GlobalHit[]> {
  const [games, players] = await Promise.all([
    api.GET("/api/games", { params: { query: { q, limit: PER_SOURCE } }, signal }).then((r) => unwrap(r)),
    api.GET("/api/games/players", { params: { query: { archived: "exclude" } }, signal }).then((r) => unwrap(r)),
  ]);
  const needle = q.toLocaleLowerCase();
  const playerHits = players.items
    .filter((p) => p.name.toLocaleLowerCase().includes(needle))
    .slice(0, PER_SOURCE)
    .map((p) => ({
      key: `player:${p.id}`,
      title: p.name,
      detail: `Player · ${p.play_count} ${p.play_count === 1 ? "play" : "plays"}`,
      to: "/games/players",
    }));
  const gameHits = games.items.map((g) => ({
    key: `game:${g.id}`,
    title: g.name,
    detail: ["Game", g.year?.toString()].filter(Boolean).join(" · "),
    to: `/games/${g.id}`,
  }));
  return [...gameHits, ...playerHits];
}

/**
 * One request per enabled module, all in parallel: the media search for Watch and Read (the
 * module-scoped `/api/search`), the games list and players for Games. A failing module shows its
 * own error and does not hide the others.
 */
export function useGlobalSearch(q: string, modules: ModuleState[]): ModuleHits[] {
  const active = q.length >= GLOBAL_SEARCH_MIN;
  const results = useQueries({
    queries: modules.map((m) => ({
      queryKey: ["global-search", m.id, q],
      enabled: active,
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        m.id === "games" ? gameHits(q, signal) : mediaHits(m.id, q, signal),
    })),
  });
  return modules.map((module, i) => {
    const r = results[i]!;
    return { module, hits: r.data ?? [], pending: active && r.isPending, error: r.error };
  });
}
