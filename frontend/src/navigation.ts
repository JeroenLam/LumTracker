import type { ComponentType } from "react";
import { SettingsIcon, StatsIcon, type IconProps } from "@/layout/icons";

/**
 * A navigation entry. For a module's own entries (`ModuleDef.navItems`) `to` is relative to the
 * module's base path (`/library` is `/watch/library`); the global entries below are absolute.
 */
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
  /** Has its own tab in the mobile bottom bar; every other entry lives under "More". */
  tab?: boolean;
}

/** Entries shared by every module (not scoped to one). Each module's own entries are in `modules/registry.ts`. */
export const NAV_ITEMS: readonly NavItem[] = [
  // Automation, Import / export and Integrations are tabs of Settings (see SETTINGS_TABS).
  { to: "/wrapped", label: "Wrapped", icon: StatsIcon, group: "primary" },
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
  { to: "/settings/sources", label: "Sources" },
  { to: "/settings/automation", label: "Automation" },
  { to: "/settings/import-export", label: "Import / export" },
  { to: "/settings/integrations", label: "Integrations", adminOnly: true },
];
