import { useState } from "react";
import { Link } from "react-router-dom";
import { FormSheet } from "@/components/FormSheet";
import { Section } from "@/components/Section";
import { statusLabel } from "@/features/library/statuses";
import { GroupsPanel } from "@/features/groups/GroupsPanel";
import { useIsMobile } from "@/ui/useUiMode";
import { useModulePath } from "@/modules/useCurrentModule";
import { useEntryDetail, type MediaDetail } from "./api";
import { EditBookForm } from "./EditBookForm";
import { secondaryClass } from "./bookFields";
import { LibraryPanel } from "./LibraryPanel";
import { RefreshNowButton } from "./RefreshNowButton";

/** The open data sources a book can come from, with the name shown for each. */
const BOOK_SOURCES: Record<string, { name: string; home: string }> = {
  openlibrary: { name: "Open Library", home: "https://openlibrary.org" },
  googlebooks: { name: "Google Books", home: "https://books.google.com" },
};

const CREDIT_LABELS: Record<string, string> = {
  author: "Author",
  translator: "Translator",
  illustrator: "Illustrator",
};

/** "English" for "en"; the code itself when the browser does not know it. */
function languageName(code: string): string {
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(code) ?? code;
  } catch {
    return code;
  }
}

function CopyValue({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <span className="font-mono">{value}</span>
      <button
        type="button"
        aria-label={`Copy ${label} ${value}`}
        onClick={() => void copy()}
        className="min-h-11 rounded-md border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
      >
        {copied ? "Copied" : "Copy"}
      </button>
      {failed && <span className="text-xs text-red-700 dark:text-red-300">Could not copy</span>}
    </span>
  );
}

/**
 * The page of one book (Read module): cover and facts, then description, genres, alternative
 * titles, credits, sources with attribution, the user's library entry (page progress included),
 * groups and related books. Each section is an accordion in the mobile layout.
 */
export function BookDetail({ media }: { media: MediaDetail }) {
  const mp = useModulePath();
  const mobile = useIsMobile();
  const entry = useEntryDetail(media.library_entry_id);
  const cover = media.images.find((i) => i.kind === "cover" || i.kind === "poster");
  const authors = media.credits.filter((c) => c.role === "author").map((c) => c.name);
  const aliases = [...new Set([media.original_title, ...media.titles.map((t) => t.title)])].filter(
    (t) => t !== media.title,
  );
  const creditGroups = Object.entries(
    media.credits.reduce<Record<string, string[]>>((acc, c) => {
      if (c.role !== "author") (acc[c.role] ??= []).push(c.name);
      return acc;
    }, {}),
  );
  const isbn13 = media.external_ids.find((x) => x.provider === "isbn13")?.external_id;
  const isbn10 = media.external_ids.find((x) => x.provider === "isbn10")?.external_id;
  const sources = media.external_ids.filter((x) => x.provider in BOOK_SOURCES);
  const year = media.start_date ? media.start_date.slice(0, 4) : null;
  // A book added by hand has no provider to refresh from (the server answers 409).
  const manual = media.source === "manual";
  const [editing, setEditing] = useState(false);

  const facts: [string, React.ReactNode][] = [];
  if (authors.length > 0) facts.push(["Authors", authors.join(", ")]);
  if (media.publisher) facts.push(["Publisher", media.publisher]);
  if (year) facts.push(["Year", year]);
  if (media.language) facts.push(["Language", languageName(media.language)]);
  if (media.edition) facts.push(["Edition", media.edition]);
  if (media.unit_count) facts.push(["Pages", String(media.unit_count)]);
  if (manual) facts.push(["Source", "Added by hand"]);

  const titleBlock = (
    <div className="min-w-0 space-y-3">
      <h1 className={mobile ? "text-xl font-bold" : "text-2xl font-bold"}>{media.title}</h1>
      {media.subtitle && <p className="text-base text-slate-600 dark:text-slate-300">{media.subtitle}</p>}
      {entry.data && <p className="text-sm text-slate-500">In your library: {statusLabel(entry.data.status)}</p>}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {facts.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-slate-500">{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
        {isbn13 && (
          <div className="contents">
            <dt className="text-slate-500">ISBN-13</dt>
            <dd>
              <CopyValue label="ISBN-13" value={isbn13} />
            </dd>
          </div>
        )}
        {isbn10 && (
          <div className="contents">
            <dt className="text-slate-500">ISBN-10</dt>
            <dd>
              <CopyValue label="ISBN-10" value={isbn10} />
            </dd>
          </div>
        )}
      </dl>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          aria-expanded={editing}
          onClick={() => setEditing(true)}
          className={secondaryClass}
        >
          Edit details
        </button>
        {!manual && <RefreshNowButton mediaId={media.id} />}
      </div>
      {editing && (
        <FormSheet title="Edit details" onClose={() => setEditing(false)}>
          <EditBookForm media={media} onClose={() => setEditing(false)} />
        </FormSheet>
      )}
    </div>
  );

  return (
    <article className={mobile ? "space-y-3" : "space-y-6"}>
      <header className={mobile ? "flex flex-col gap-3" : "flex gap-6"}>
        {cover ? (
          <img
            src={cover.url}
            alt={`Cover of ${media.title}`}
            className={`shrink-0 rounded-lg object-cover ${mobile ? "w-32 self-center" : "w-44 self-start"}`}
          />
        ) : (
          <div
            aria-hidden="true"
            className={`flex shrink-0 items-center justify-center rounded-lg bg-slate-200 text-4xl text-slate-400 dark:bg-slate-800 ${
              mobile ? "h-44 w-32 self-center" : "h-64 w-44 self-start"
            }`}
          >
            {media.title.charAt(0).toUpperCase()}
          </div>
        )}
        {titleBlock}
      </header>

      {media.description && (
        <Section id="desc-heading" title="Description" className="space-y-1">
          <p className="whitespace-pre-line text-sm leading-relaxed">{media.description}</p>
        </Section>
      )}

      {media.genres.length > 0 && (
        <Section id="tags-heading" title="Genres" defaultOpen headingClass="text-xs font-medium uppercase tracking-wide text-slate-500">
          <ul className="flex flex-wrap gap-1.5 text-xs">
            {media.genres.map((g) => (
              <li key={g} className="rounded-full bg-brand-100 px-2 py-0.5 text-brand-800 dark:bg-slate-800 dark:text-slate-200">
                {g}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {aliases.length > 0 && (
        <Section id="aka-heading" title="Also known as" className="space-y-1">
          <ul aria-label="Alternative titles" className="space-y-0.5 text-sm text-slate-600 dark:text-slate-400">
            {aliases.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        </Section>
      )}

      {creditGroups.length > 0 && (
        <Section id="credits-heading" title="Credits" className="space-y-1">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            {creditGroups.map(([role, names]) => (
              <div key={role} className="contents">
                <dt className="text-slate-500">{CREDIT_LABELS[role] ?? role}</dt>
                <dd>{names.join(", ")}</dd>
              </div>
            ))}
          </dl>
        </Section>
      )}

      {sources.length > 0 && (
        <Section id="src-heading" title="Sources" className="space-y-2">
          <ul className="space-y-1 text-sm">
            {sources.map((x) => {
              const src = BOOK_SOURCES[x.provider]!;
              return (
                <li key={`${x.provider}-${x.external_id}`}>
                  <a
                    href={x.url ?? src.home}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="text-brand-600 underline dark:text-brand-500"
                  >
                    {src.name}
                  </a>{" "}
                  <span className="text-slate-500">{x.external_id}</span>
                </li>
              );
            })}
          </ul>
          <p data-testid="attribution" className="text-xs text-slate-500">
            Book data from{" "}
            {sources.map((x, i) => (
              <span key={x.provider}>
                {i > 0 && (i === sources.length - 1 ? " and " : ", ")}
                {BOOK_SOURCES[x.provider]!.name}
              </span>
            ))}
            . Covers and descriptions belong to their owners and are shown for personal use.
          </p>
        </Section>
      )}

      <LibraryPanel media={media} entry={entry} />

      <GroupsPanel mediaId={media.id} entryId={media.library_entry_id} />

      {media.relations.length > 0 && (
        <Section id="rel-heading" title="Related" className="space-y-1">
          <ul className="space-y-1 text-sm">
            {media.relations.map((r) => (
              <li key={`${r.relation_type}-${r.media.id}`}>
                <span className="mr-2 text-slate-500">{r.relation_type.replace(/_/g, " ")}</span>
                <Link to={mp(`/media/${r.media.id}`)} className="text-brand-600 underline dark:text-brand-500">
                  {r.media.title}
                </Link>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </article>
  );
}
