# Search UI

`/watch/search` and `/read/search` (`src/pages/SearchPage.tsx`, components in `src/features/search/`)
let a user find works and add them to their library. The search box in the header searches every
enabled module at once ([modules](modules.md#module-homes-hub-and-global-search)).

* The query and media-type tab live in the URL (`?q=&type=`), so searches are linkable and
  survive reload. Typing is debounced (300 ms) into the URL; Enter applies immediately and
  clearing the box resets at once.
* Tabs are "All" plus one per entry in `MEDIA_TYPES` (`src/config/mediaTypes.ts`); a new
  media type needs only that config entry.
* A strip under the box shows each provider's outcome (`ok` with count, `failed`,
  `timed out`) with a notice when results may be incomplete; see [search](search.md). Sources
  the user turned off are not listed there; the strip says "N sources turned off - manage"
  with a link to [Settings](ui-settings.md) and shows the server's `message` when nothing could
  be asked.
* Each result card has a status picker and **Add**. Results with a `media_id` are added by id,
  others by `provider` + `external_id` + `media_type` of the first source. On success the
  card flips to "In library" (search cache updated, `["library"]` queries invalidated). A
  `409` is treated as already in the library; other errors show inline and can be retried.
