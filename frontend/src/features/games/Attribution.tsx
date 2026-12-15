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
