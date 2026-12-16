/** BoardGameGeek's terms require this credit wherever their data is shown or searched. */
export function BggAttribution({ href = "https://boardgamegeek.com", className = "" }: { href?: string; className?: string }) {
  return (
    <p className={`text-xs text-slate-500 ${className}`}>
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="font-medium underline hover:text-brand-600 dark:hover:text-brand-500"
      >
        Powered by BoardGameGeek
      </a>
    </p>
  );
}

/**
 * Steam store credit: where the data comes from (the store name and link) and Valve's trademark
 * line. Shown wherever Steam data is searched or shown. The wording is not checked against Valve's
 * current terms (see docs/providers/steam.md).
 */
export function SteamAttribution({ className = "" }: { className?: string }) {
  return (
    <p className={`text-xs text-slate-500 ${className}`}>
      Data from the{" "}
      <a
        href="https://store.steampowered.com"
        target="_blank"
        rel="noopener noreferrer"
        className="font-medium underline hover:text-brand-600 dark:hover:text-brand-500"
      >
        Steam store
      </a>
      . Steam and the Steam logo are trademarks of Valve Corporation.
    </p>
  );
}
