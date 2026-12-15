import { PageTitle } from "@/components/PageTitle";

/** Placeholder landing page of the Games module; the real screens arrive with the board game issues. */
export function GamesHomePage() {
  return (
    <section>
      <PageTitle>Games</PageTitle>
      <div className="mt-4 rounded-lg border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
        <p className="font-medium">Board games are coming soon.</p>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Track the games you own, who you play with and who wins. Nothing to see here yet.
        </p>
      </div>
    </section>
  );
}
