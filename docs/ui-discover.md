# Discover UI

`/watch/discover` and `/read/discover` (`src/pages/DiscoverPage.tsx`, components in `src/features/discover/`) show works
to try next. See [discovery](discovery.md) for the API.

* Tabs: **Seasonal** (current anime season), **Trending**, **Popular** and **Because you liked**
  (a picker of your library entries). The tab, media type, and chosen entry live in the URL
  (`?tab=&type=&entry=`), so a view is linkable.
* Cards, the status picker and **Add** are the search feature's (`ResultCard`, `AddToLibrary`),
  so adding works the same way; an added card flips to "In library" and disappears from the
  list on the next refresh.
* A provider strip shows which sources failed or timed out, as on the search page (including "N sources turned off - manage").
* The media page has a **Similar works** block (`SimilarWorks`) fed by `kind=because&media_id=`;
  it stays hidden when nothing is suggested.
