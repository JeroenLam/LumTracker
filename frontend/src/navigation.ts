/** Top-level navigation entries. Feature issues add their page here and in `routes.tsx`. */
export interface NavItem {
  to: string;
  label: string;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { to: "/library", label: "Library" },
  { to: "/search", label: "Search" },
  { to: "/calendar", label: "Calendar" },
  { to: "/import-export", label: "Import / export" },
];
