/** Top-level navigation entries. Feature issues add their page here and in `routes.tsx`. */
export interface NavItem {
  to: string;
  label: string;
  /** Only shown to administrators. */
  adminOnly?: boolean;
  /** Match the exact path only (so `/settings` is not active on `/settings/integrations`). */
  end?: boolean;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { to: "/home", label: "Home" },
  { to: "/library", label: "Library" },
  { to: "/groups", label: "Groups" },
  { to: "/search", label: "Search" },
  { to: "/discover", label: "Discover" },
  { to: "/calendar", label: "Calendar" },
  { to: "/stats", label: "Stats" },
  { to: "/automation", label: "Automation" },
  { to: "/import-export", label: "Import / export" },
  { to: "/settings", label: "Settings", end: true },
  { to: "/settings/integrations", label: "Integrations", adminOnly: true },
];
