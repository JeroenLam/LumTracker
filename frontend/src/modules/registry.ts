import type { ComponentType } from "react";
import { GamesIcon, ReadIcon, WatchIcon, type IconProps } from "@/layout/icons";
import type { NavItem } from "@/navigation";

export type ModuleId = "watch" | "read" | "games";

/**
 * A sub-application. Mirrors the backend registry (`lumtracker/modules`); `GET /api/modules` is
 * the source of truth for labels, media types and the per-user enabled flag, this adds what only
 * the frontend knows (icon, base path, navigation).
 */
export interface ModuleDef {
  id: ModuleId;
  label: string;
  icon: ComponentType<IconProps>;
  /** URL prefix of the module's routes (`/watch/library`, ...). Routes move here in #70. */
  basePath: `/${ModuleId}`;
  /** Media types the module owns (strings; `book` joins with the books issues). */
  mediaTypes: readonly string[];
  /** The module's own navigation section. Empty until the module shell exists (#70). */
  navItems: readonly NavItem[];
}

/** Display order. Keep in step with the backend registry. */
export const MODULES: readonly ModuleDef[] = [
  {
    id: "watch",
    label: "Watch",
    icon: WatchIcon,
    basePath: "/watch",
    mediaTypes: ["anime", "movie", "series"],
    navItems: [],
  },
  {
    id: "read",
    label: "Read",
    icon: ReadIcon,
    basePath: "/read",
    mediaTypes: ["manga"],
    navItems: [],
  },
  { id: "games", label: "Games", icon: GamesIcon, basePath: "/games", mediaTypes: [], navItems: [] },
];

export function getModule(id: ModuleId): ModuleDef {
  const found = MODULES.find((m) => m.id === id);
  if (!found) throw new Error(`unknown module ${id}`);
  return found;
}

/** The module that owns a media type, or `undefined` for one no module lists. */
export function moduleOfMediaType(mediaType: string): ModuleDef | undefined {
  return MODULES.find((m) => m.mediaTypes.includes(mediaType));
}
