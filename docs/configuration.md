# Configuration reference

Settings are read, highest priority first, from:

1. environment variables prefixed `LUMTRACKER_` (nested sections use a double underscore,
   e.g. `LUMTRACKER_AUTH__MODE`),
2. an optional `<data_dir>/config.toml` (nested sections are TOML tables),
3. built-in defaults.

Most deployments only need a handful of variables; everything else has a sensible default.
Notification channels, integration instances and their credentials are managed in the UI and
stored in the database, not here.

## General

| Variable | Default | Description |
|---|---|---|
| `LUMTRACKER_DATA_DIR` | `/data` | SQLite database, `config.toml`, image cache and `secret.key`. |
| `LUMTRACKER_STATIC_DIR` | `/app/static` | Built web UI. Rarely changed. |
| `LUMTRACKER_DATABASE_URL` | SQLite in the data dir | Override the database URL (advanced). |
| `LUMTRACKER_HOST` / `LUMTRACKER_PORT` | `0.0.0.0` / `8000` | Bind address of the server. |
| `LUMTRACKER_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `LUMTRACKER_LOG_JSON` | `false` | Emit logs as JSON lines. |
| `LUMTRACKER_SECRET_KEY` | generated | Key that encrypts stored credentials; see [Secrets](#secrets). |
| `LUMTRACKER_PREVIOUS_SECRET_KEYS` | none | Older keys, still accepted for decryption after a rotation. |
| `TZ` | `UTC` | Container time zone (compose passes it through). |

The repository ships a `.env.example` with the variables the compose file forwards; copy it to
`.env` to set them.

## Authentication (`auth`)

See [auth.md](auth.md) for the model. Prefix `LUMTRACKER_AUTH__`.

| Setting | Default | Description |
|---|---|---|
| `MODE` | `local` | `local` (accounts and sessions) or `proxy` (trust a header from your reverse proxy). |
| `SESSION_TTL_DAYS` | `30` | Session lifetime. |
| `COOKIE_NAME` | `lumtracker_session` | Session cookie name. |
| `COOKIE_SECURE` | auto | Force the `Secure` flag on (set it behind HTTPS). |
| `SETUP_TOKEN` | none | If set, first-run setup requires this token. Recommended when exposed to a network. |
| `MIN_PASSWORD_LENGTH` | `10` | Minimum password length. |
| `LOGIN_MAX_FAILURES` / `LOGIN_WINDOW_MINUTES` | `5` / `15` | Login throttling. |
| `PROXY_HEADER` | `Remote-User` | Header carrying the user name in proxy mode. |
| `PROXY_TRUSTED_NETWORKS` | none | CIDR list allowed to set that header. Required in proxy mode. |
| `PROXY_AUTO_CREATE` | `true` | Create users on first sight in proxy mode. |
| `PROXY_ADMINS` | none | User names that become admins in proxy mode. |

## Metadata providers (`providers`)

One table per provider; see the pages in [providers/](providers/). Every provider accepts
`enabled` (default `true`) and `priority` (lower wins when merging). Other keys are
provider options such as `api_key` or `rate_limit_per_minute`.

```toml
[providers.tmdb]
api_key = "..."

[providers.mangadex]
enabled = false
```

MangaUpdates ([providers/mangaupdates.md](providers/mangaupdates.md)) needs no key and is on by default; its options are `timeout_seconds` (15), `retries` (2) and `deadline_seconds` (25).

Open Library ([providers/openlibrary.md](providers/openlibrary.md)) serves books, needs no key and is on by default; its options are `timeout_seconds` (15), `retries` (2), `deadline_seconds` (25) and `language` (`eng`, the preferred edition language).

TMDB (`api_key`) and MyAnimeList ([providers/mal.md](providers/mal.md), `client_id`) need a
credential; each is shown as disabled, with the reason, in `GET /api/providers` until it is set.

Google Books ([providers/googlebooks.md](providers/googlebooks.md)) works without a key at a low
quota and is on by default; an optional `api_key` (`[providers.googlebooks] api_key = "..."` or
`LUMTRACKER_PROVIDERS__GOOGLEBOOKS__API_KEY`) raises the quota. It also accepts `language`
(restricts search results to one language, such as `nl`).

BoardGameGeek ([providers/bgg.md](providers/bgg.md), `token`) is not a media provider: it is the
source for adding games and is configured the same way (`[providers.bgg] token = "..."` or
`LUMTRACKER_PROVIDERS__BGG__TOKEN`). The token is needed for searching BoardGameGeek when adding a
game and for the BGG import of collection and plays. Without it those fail with a clear message;
games can still be created by hand. `[providers.bgg] enabled = false` switches the source off.

Provider names used in `[providers.<name>]` and `LUMTRACKER_PROVIDERS__<NAME>__…`: `anilist`, `jikan`,
`mangadex`, `mangaupdates`, `mal`, `tmdb`, `openlibrary`, `googlebooks` and `bgg`.

Empty values: a string option left empty (`LUMTRACKER_PROVIDERS__TMDB__API_KEY=`) counts as not set.
Options that are booleans, lists or JSON (`LUMTRACKER_AUTH__COOKIE_SECURE`,
`LUMTRACKER_AUTH__PROXY_TRUSTED_NETWORKS`, `LUMTRACKER_PREVIOUS_SECRET_KEYS`) must be left out
entirely when unused, because an empty value is an error for them. The compose file and
`.env.example` follow that rule.

## Aggregation (`aggregation`)

See [aggregation.md](aggregation.md). Prefix `LUMTRACKER_AGGREGATION__`.

| Setting | Default | Description |
|---|---|---|
| `FIELD_PRIORITY` | built in | Per field group, the order of providers to prefer when merging. The `latest_chapter` group defaults to `mangaupdates`, then `mangadex`. |
| `FUZZY_MATCHING` | `true` | Match titles across providers when no shared id exists. |
| `MATCH_THRESHOLD` | `0.9` | Minimum title similarity for a fuzzy match. |
| `PROVIDER_TIMEOUT` | `30` | Seconds to wait for one provider call, retries included. Keep it above the provider's own deadline (default 25 s, Jikan 28 s). |
| `METADATA_TTL_HOURS`, `UNITS_TTL_HOURS` | built in | Per media type refresh intervals. |
| `CACHE_IMAGES` | `true` | Keep posters and backdrops in the data dir. |

## Scheduler (`scheduler`)

See [scheduler.md](scheduler.md). Prefix `LUMTRACKER_SCHEDULER__`.

| Setting | Default | Description |
|---|---|---|
| `ENABLED` | `true` | Turn all background jobs off with `false`. |
| `STARTUP_DELAY_SECONDS` | `30` | Wait after boot before the first run. |
| `REFRESH_AIRING_INTERVAL_MINUTES` | `30` | Refresh items that are currently releasing. |
| `DETECT_NEW_UNITS_INTERVAL_MINUTES` | `15` | Look for new episodes and chapters. |
| `REFRESH_STALE_INTERVAL_HOURS` | `24` | Refresh everything else. |
| `RUN_INTEGRATIONS_INTERVAL_MINUTES` | `1` | How often due integration syncs are checked. |

## Notifications (`notifications`)

Channels are managed in the UI and documented in [notifications.md](notifications.md).
`LUMTRACKER_NOTIFICATIONS__TIMEOUT_SECONDS` (default `10`) bounds each delivery.

## Integrations (`integrations`)

See [integrations.md](integrations.md). Prefix `LUMTRACKER_INTEGRATIONS__`.

| Setting | Default | Description |
|---|---|---|
| `WEBHOOK_MAX_BYTES` | `262144` | Largest accepted webhook body. |
| `WEBHOOK_RATE_LIMIT_PER_MINUTE` | `120` | Webhook requests per minute. |
| `WEBHOOK_MAX_PENDING` | `20` | Queued webhook-triggered syncs per instance. |
| `RUN_TIMEOUT_SECONDS` | `1800` | A single sync run is cancelled after this long. |
| `LOG_RETENTION` | `100` | Sync log entries kept per instance. |

## Secrets

Credentials entered in the UI (API keys, tokens, passwords) are encrypted before storage. The
key comes from `LUMTRACKER_SECRET_KEY`, otherwise from `<data_dir>/secret.key`, generated on
first start with mode `0600`. Back the key up together with the database. Without it the
stored credentials cannot be recovered and must be entered again; nothing else is affected.
To rotate, set the new key as `LUMTRACKER_SECRET_KEY` and put the old one in
`LUMTRACKER_PREVIOUS_SECRET_KEYS`.
