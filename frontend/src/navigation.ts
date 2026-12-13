import type { ComponentType } from "react";
import {
  CalendarIcon,
  DiscoverIcon,
  GroupsIcon,
  HomeIcon,
  LibraryIcon,
  SearchIcon,
  SettingsIcon,
  StatsIcon,
  type IconProps,
} from "@/layout/icons";

/** Top-level navigation entries. Feature issues add their page here and in `routes.tsx`. */
export interface NavItem {
  to: string;
  label: string;
  icon: ComponentType<IconProps>;
  /** `primary` items fill the sidebar; `bottom` items are pinned to its foot. */
  group: "primary" | "bottom";
  /** Only shown to administrators. */
  adminOnly?: boolean;
  /** Match the exact path only (so e.g. `/settings` would not be active on `/settings/general`). */
  end?: boolean;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { to: "/home", label: "Home", icon: HomeIcon, group: "primary" },
  { to: "/library", label: "Library", icon: LibraryIcon, group: "primary" },
  { to: "/groups", label: "Groups", icon: GroupsIcon, group: "primary" },
  { to: "/search", label: "Search", icon: SearchIcon, group: "primary" },
  { to: "/discover", label: "Discover", icon: DiscoverIcon, group: "primary" },
  { to: "/calendar", label: "Calendar", icon: CalendarIcon, group: "primary" },
  { to: "/stats", label: "Stats", icon: StatsIcon, group: "primary" },
  // Automation, Import / export and Integrations are tabs of Settings (see SETTINGS_TABS).
  { to: "/settings", label: "Settings", icon: SettingsIcon, group: "bottom" },
];

/** A tab of the Settings page; each is its own route under `/settings`. */
export interface SettingsTab {
  to: string;
  label: string;
  /** Only shown to (and reachable by) administrators. */
  adminOnly?: boolean;
}

export const SETTINGS_TABS: readonly SettingsTab[] = [
  { to: "/settings/general", label: "General" },
  { to: "/settings/automation", label: "Automation" },
  { to: "/settings/import-export", label: "Import / export" },
  { to: "/settings/integrations", label: "Integrations", adminOnly: true },
];

/** Destinations with their own tab in the mobile bottom bar; every other entry lives under "More". */
export const MOBILE_TAB_PATHS: readonly string[] = ["/home", "/library", "/search", "/calendar"];
