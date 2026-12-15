import type { ImportReport } from "./api";

function Count({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border border-slate-200 px-3 py-2 dark:border-slate-800">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-xl font-semibold">{value}</dd>
    </div>
  );
}

function Section({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  if (count === 0) return null;
  return (
    <details className="rounded-md border border-slate-200 dark:border-slate-800">
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
        {title} ({count})
      </summary>
      <div className="border-t border-slate-200 px-3 py-2 dark:border-slate-800">{children}</div>
    </details>
  );
}

/** Step 2: what the dry run found, with the unmatched and conflicting entries to review. */
export function PreviewStep({
  report,
  onBack,
  onContinue,
}: {
  report: ImportReport;
  onBack: () => void;
  onContinue: () => void;
}) {
  const importable = report.matched.length + report.to_fetch.length;
  return (
    <div className="space-y-4">
      <dl aria-label="Preview summary" className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        <Count label="Entries" value={report.total} />
        <Count label="Already known" value={report.matched.length} />
        <Count label="To fetch" value={report.to_fetch.length} />
        <Count label="Already in library" value={report.conflicts.length + report.unchanged} />
        <Count label="Cannot import" value={report.unmatched.length} />
      </dl>
      {report.games && (
        <p aria-label="Games preview" className="text-sm text-slate-600 dark:text-slate-400">
          Games: {report.games.games_to_create} new games, {report.games.players_to_create} new players and{" "}
          {report.games.plays_to_create} new plays ({report.games.games_existing} games,{" "}
          {report.games.players_existing} players and {report.games.plays_existing} plays already exist
          {report.games.plays_invalid > 0 ? `, ${report.games.plays_invalid} plays cannot be restored` : ""}).
        </p>
      )}
      <Section title="Cannot be imported" count={report.unmatched.length}>
        <ul className="space-y-1 text-sm">
          {report.unmatched.map((u) => (
            <li key={u.index}>
              <span className="font-medium">{u.title}</span>{" "}
              <span className="text-slate-500">{u.reason}</span>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Already in your library, with differences" count={report.conflicts.length}>
        <ul className="space-y-3 text-sm">
          {report.conflicts.map((c) => (
            <li key={c.index}>
              <p className="font-medium">{c.media_title}</p>
              <table className="mt-1 text-left text-xs">
                <thead>
                  <tr className="text-slate-500">
                    <th className="pr-4 font-medium">Field</th>
                    <th className="pr-4 font-medium">Now</th>
                    <th className="font-medium">Import</th>
                  </tr>
                </thead>
                <tbody>
                  {c.changes.map((ch) => (
                    <tr key={ch.field}>
                      <td className="pr-4">{ch.field}</td>
                      <td className="pr-4">{ch.current ?? "-"}</td>
                      <td>{ch.incoming ?? "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Warnings" count={report.warnings.length}>
        <ul className="list-disc pl-5 text-sm">
          {report.warnings.map((w, i) => (
            <li key={i}>{w}</li>
          ))}
        </ul>
      </Section>
      {report.to_fetch.length > 0 && (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          {report.to_fetch.length} entries are not in your database yet and will be fetched from their
          metadata provider; this can take a while.
        </p>
      )}
      <div className="flex gap-2">
        <button
          type="button"
          onClick={onBack}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm dark:border-slate-700"
        >
          Back
        </button>
        <button
          type="button"
          onClick={onContinue}
          disabled={importable === 0}
          className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
        >
          Continue
        </button>
      </div>
    </div>
  );
}
