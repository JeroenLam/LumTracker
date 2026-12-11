import { useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { feedUrl, useFeedStatus, useRevokeFeed, useRotateFeed } from "./feedApi";

const button =
  "rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium hover:bg-slate-100 disabled:opacity-60 dark:border-slate-700 dark:hover:bg-slate-800";

/**
 * Subscribe to the release calendar from an external calendar app. The URL contains a secret
 * token that the server stores hashed, so it can be shown only once, right after it is created.
 */
export function CalendarFeedCard() {
  const status = useFeedStatus();
  const rotate = useRotateFeed();
  const revoke = useRevokeFeed();
  const [url, setUrl] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const enabled = status.data?.enabled ?? false;

  async function copy() {
    if (!url) return;
    await navigator.clipboard.writeText(url);
    setCopied(true);
  }

  function generate() {
    setCopied(false);
    rotate.mutate(undefined, { onSuccess: (created) => setUrl(feedUrl(created.path)) });
  }

  return (
    <section
      aria-labelledby="feed-heading"
      className="mt-8 rounded-lg border border-slate-200 p-4 dark:border-slate-800"
    >
      <h2 id="feed-heading" className="text-lg font-semibold">
        Calendar subscription
      </h2>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
        Add your upcoming releases to Google Calendar, Apple Calendar or any app that accepts an iCalendar
        (.ics) URL. Anyone with the link can read the feed (and only the feed), so keep it private; generating
        a new link or disabling the feed invalidates the old one.
      </p>
      {status.isError && <ErrorMessage error={status.error} className="mt-2" />}
      {url && (
        <div className="mt-3 space-y-2">
          <p className="text-sm font-medium">Your feed URL (shown only now, copy it before leaving):</p>
          <input
            readOnly
            aria-label="Feed URL"
            value={url}
            onFocus={(e) => e.currentTarget.select()}
            className="w-full rounded-md border border-slate-300 bg-transparent px-2 py-1 font-mono text-xs dark:border-slate-700"
          />
          <button type="button" className={button} onClick={() => void copy()}>
            Copy URL
          </button>
          {copied && (
            <span role="status" className="ml-2 text-sm text-emerald-700 dark:text-emerald-300">
              Copied.
            </span>
          )}
        </div>
      )}
      {!url && enabled && (
        <p className="mt-3 text-sm">
          The feed is enabled. The link cannot be shown again; generate a new one to get a fresh URL.
        </p>
      )}
      <div className="mt-3 flex gap-2">
        <button type="button" className={button} disabled={rotate.isPending || status.isPending} onClick={generate}>
          {enabled ? "Generate new link" : "Enable calendar feed"}
        </button>
        {enabled && (
          <button
            type="button"
            className={button}
            disabled={revoke.isPending}
            onClick={() => revoke.mutate(undefined, { onSuccess: () => setUrl(null) })}
          >
            Disable feed
          </button>
        )}
      </div>
      {rotate.isError && <ErrorMessage error={rotate.error} className="mt-2" />}
      {revoke.isError && <ErrorMessage error={revoke.error} className="mt-2" />}
    </section>
  );
}
