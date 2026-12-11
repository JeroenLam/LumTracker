/** Top-level navigation entries. Feature issues add their page here and in `routes.tsx`. */
export interface NavItem {
  to: string;
  label: string;
  /** Only shown to administrators. */
  adminOnly?: boolean;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { to: "/library", label: "Library" },
  { to: "/search", label: "Search" },
  { to: "/discover", label: "Discover" },
  { to: "/calendar", label: "Calendar" },
  { to: "/stats", label: "Stats" },
  { to: "/automation", label: "Automation" },
  { to: "/import-export", label: "Import / export" },
  { to: "/settings/integrations", label: "Integrations", adminOnly: true },
];
