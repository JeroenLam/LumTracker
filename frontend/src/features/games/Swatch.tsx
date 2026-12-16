/** A colour dot for a player or a group; transparent when there is no colour. */
export function Swatch({ colour }: { colour: string | null }) {
  return (
    <span
      aria-hidden="true"
      className="size-4 shrink-0 rounded-full border border-slate-300 dark:border-slate-600"
      style={{ background: colour ?? "transparent" }}
    />
  );
}
