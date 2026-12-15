import type { ComponentType } from "react";
import {
  CalendarIcon,
  DiscoverIcon,
  GamesIcon,
  GroupsIcon,
  HomeIcon,
  LibraryIcon,
  PlusIcon,
  ReadIcon,
  SearchIcon,
  StatsIcon,
  WatchIcon,
  type IconProps,
} from "@/layout/icons";
import { MEDIA_TYPES, type MediaTypeConfig } from "@/config/mediaTypes";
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
  /** URL prefix of the module's routes (`/watch/library`, ...). */
  basePath: `/${ModuleId}`;
  /** Media types the module owns (strings). */
  mediaTypes: readonly string[];
  /** The module's own navigation section; `to` is relative to `basePath`. */
  navItems: readonly NavItem[];
}

/** The screens a media module (Watch, Read) has. */
const MEDIA_NAV: readonly NavItem[] = [
  { to: "/home", label: "Home", icon: HomeIcon, group: "primary", tab: true },
  { to: "/library", label: "Library", icon: LibraryIcon, group: "primary", tab: true },
  { to: "/groups", label: "Groups", icon: GroupsIcon, group: "primary" },
  { to: "/search", label: "Search", icon: SearchIcon, group: "primary", tab: true },
  { to: "/discover", label: "Discover", icon: DiscoverIcon, group: "primary" },
  { to: "/calendar", label: "Calendar", icon: CalendarIcon, group: "primary", tab: true },
  { to: "/stats", label: "Stats", icon: StatsIcon, group: "primary" },
];

/** Display order. Keep in step with the backend registry. */
export const MODULES: readonly ModuleDef[] = [
  {
    id: "watch",
    label: "Watch",
    icon: WatchIcon,
    basePath: "/watch",
    mediaTypes: ["anime", "movie", "series"],
    navItems: MEDIA_NAV,
  },
  {
    id: "read",
    label: "Read",
    icon: ReadIcon,
    basePath: "/read",
    mediaTypes: ["manga", "book"],
    navItems: MEDIA_NAV,
  },
  {
    id: "games",
    label: "Games",
    icon: GamesIcon,
    basePath: "/games",
    mediaTypes: [],
    navItems: [
      { to: "/home", label: "Home", icon: HomeIcon, group: "primary", tab: true },
      { to: "/library", label: "Games", icon: GamesIcon, group: "primary", tab: true },
      { to: "/players", label: "Players", icon: GroupsIcon, group: "primary", tab: true },
      { to: "/plays/new", label: "Log play", icon: PlusIcon, group: "primary", tab: true },
      { to: "/stats", label: "Stats", icon: StatsIcon, group: "primary" },
    ],
  },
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

/** The module a URL path belongs to (`/read/library` is Read), or `undefined` for a global path. */
export function moduleOfPath(pathname: string): ModuleDef | undefined {
  return MODULES.find((m) => pathname === m.basePath || pathname.startsWith(`${m.basePath}/`));
}

/** The media types of a module with their UI config: what its type chips and filters offer. */
export function mediaTypesOfModule(id: ModuleId): MediaTypeConfig[] {
  const owned = getModule(id).mediaTypes;
  return MEDIA_TYPES.filter((t) => owned.includes(t.id));
}
