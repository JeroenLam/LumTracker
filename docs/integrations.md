# Integrations

Integrations connect LumTracker to other systems (Sonarr, Radarr, Jellyfin, Plex, ...). This
page is for people running LumTracker; to build a connector see
[writing-an-integration.md](writing-an-integration.md). The settings UI is described in
[ui-integrations.md](ui-integrations.md).

Connectors appear under *Settings > Integrations > Add integration* (administrators) automatically. Available:

| Connector | What it does |
| --- | --- |
| [Jellyfin](integrations/jellyfin.md) | Two-way per-episode/movie watch state, webhook, live scrobbling, "Play in Jellyfin" |
| [Plex](integrations/plex.md) | Two-way per-episode/movie watch state, webhook (Plex Pass), live scrobbling, "Play in Plex" |

Available connectors:

| Connector | Does | Guide |
| --- | --- | --- |
| Sonarr | Imports your series library, adds/monitors tracked series and anime, shows download state per episode | [integrations/sonarr.md](integrations/sonarr.md) |
| Radarr | The same for movies | [integrations/radarr.md](integrations/radarr.md) |

## Concepts

* **Connector**: the code for one kind of system (for example "Sonarr").
* **Instance**: one configured connection (your Sonarr at `http://nas:8989`). You can have
  several instances of a connector. Every instance belongs to the administrator who created
  it and synchronises *that user's* library.
* **Direction**: `in` (remote -> LumTracker), `out` (LumTracker -> remote) or `both` (in, then
  out). A connector only offers the directions it supports.
* **Conflict policy**: what happens when both sides know an item and disagree.
* **Sync log**: every run is recorded with counts, a summary, the whole-run error (if any) and
  the items that failed.

All integration endpoints require an administrator, except the webhook receiver.

## Conflict policies

A conflict exists when LumTracker and the remote both have the item and differ in **status,
progress or score**. A field one side does not track (a remote without scores, for example) is
never a difference, and different timestamps alone are not a conflict. Items that exist on only
one side are simply created on the other (when the direction allows it); no policy is involved.

| Policy | Winner | Notes |
| --- | --- | --- |
| `lumtracker_wins` (default) | LumTracker | The remote is overwritten with LumTracker's values on `out`; on `in` nothing in LumTracker is changed for conflicting items. The safe choice. |
| `remote_wins` | The remote | On `in` LumTracker takes the remote's values; on `out` nothing on the remote is changed for conflicting items. |
| `newest_wins` | Whichever changed last | Compares the sides' last-change timestamps. A side without a timestamp loses to one with it. On a tie, or when neither has a timestamp, LumTracker wins. |

The winner's **whole** `(status, progress, score)` set is used; values are never mixed from
both sides, so the result is always a state one side actually had. The number of decided
conflicts is shown in the sync log (`conflicts`).

## Credentials

Secret settings (API keys, tokens, passwords) are encrypted before they are stored, using
Fernet (AES + HMAC) with a key derived from the **master key**:

1. `LUMTRACKER_SECRET_KEY` (or `secret_key` in `config.toml`) if set: any random string of at
   least 16 characters, for example `openssl rand -base64 48`.
2. Otherwise `<data_dir>/secret.key`, generated on first start with permissions `0600`. It lives
   in the data volume, so back it up *with* the database; without the key the stored secrets
   cannot be recovered (everything else still works; re-enter the secrets).

Secrets are write-only: the API reports only *whether* a secret is set, the UI shows an empty
field ("leave blank to keep"), and error messages and sync logs have all known secret values
removed (`***`) before they are stored. Secrets are never logged.

A wrong or lost key fails safely: runs and connection tests report "stored credentials cannot
be decrypted with the current secret key", other settings stay editable, and re-entering the
secret fixes the instance.

### Rotating the key

1. Set the new key in `LUMTRACKER_SECRET_KEY` and move the old one to
   `LUMTRACKER_PREVIOUS_SECRET_KEYS` (a JSON list, `["old-key"]`; or `previous_secret_keys` in
   `config.toml`).
2. Restart. At startup every stored secret is re-encrypted under the new key.
3. Remove `LUMTRACKER_PREVIOUS_SECRET_KEYS` after that restart.

When using the key file, rotate by moving `secret.key` aside, putting its contents in
`previous_secret_keys`, and restarting (a new file is generated).

## Scheduling

An instance with an *interval* (minimum 5 minutes) is run by the scheduler job
`run_integrations`, which wakes every minute and starts instances whose last run finished at
least one interval ago (or that never ran). An instance without an interval runs only
manually or through its webhook. **Runs never overlap**: a manual run on a busy instance is
rejected (`409`), a scheduled tick skips it, and webhook deliveries wait for the running sync.
A run is cancelled after `integrations.run_timeout_seconds` (default 30 minutes). A run
interrupted by a restart is recorded as failed. Disabled instances never run automatically.

Run state (`last_*`, counters) mirrors the scheduler's [job state](scheduler.md#state-and-restarts).
The newest 100 sync-log entries per instance are kept (`integrations.log_retention`).

## Webhooks

Connectors that support it can receive events from the remote (for example "episode
imported") instead of waiting for the next interval. Such an instance gets a webhook secret
when it is created; it is **shown once** and only its hash is stored. Rotate it with
*New webhook secret* (or `POST .../webhook-secret`); turn the webhook off with
`DELETE .../webhook-secret`.

```
POST /api/integrations/webhook/{instance_id}
X-Webhook-Secret: <secret>          # or ?token=<secret>
Content-Type: application/json

{ ...a JSON object, up to 256 KiB... }
```

Prefer the header: query strings tend to appear in reverse-proxy and server access logs.

* Every authentication failure (wrong or missing secret, unknown instance, disabled instance,
  webhook switched off) returns the **same** `401` after the same amount of work, so nothing
  reveals which instances exist. The secret is compared in constant time. A webhook with no
  secret can never be opened, not even with an empty value.
* Success is `202`: the event is processed in the background (queued behind a running sync of
  the same instance, at most 20 waiting; more get `429`). The outcome is in the sync log with
  trigger `webhook`.
* Bodies over `integrations.webhook_max_bytes` (256 KiB) get `413` and are not processed; the
  body is only read after authentication. More than `integrations.webhook_rate_limit_per_minute`
  (120) requests per minute from one address to one instance get `429`.
* Credentials headers (`X-Webhook-Secret`, `Authorization`, `Cookie`) are not passed on to
  the connector.
* The body may also be `multipart/form-data` with a JSON `payload` field (what Plex sends);
  other parts are ignored. Systems that cannot send headers use `?token=`.

## Events

After every run `IntegrationSyncFinished` is published on the [event bus](scheduler.md#events)
(`instance_id`, `integration_id`, `name`, `trigger`, `direction`, `status`, counts, `error`).
The event never contains credentials.

## API (administrators only)

| Endpoint | Description |
| --- | --- |
| `GET /api/integrations` | Installed connectors with capabilities and the config form description |
| `GET/POST /api/integrations/instances` | List / create instances (`201`; the response of a create includes `webhook_secret` once) |
| `GET/PATCH/DELETE /api/integrations/instances/{id}` | Read / partially update / delete (the log goes with it). In `config`, omitted keys and blank secrets keep their value; `null` clears an optional secret |
| `POST .../{id}/test` | Check the connection settings (`{ok, message, details}`); nothing is recorded |
| `POST .../{id}/run` | Start a sync now (`202`, background). `409` if disabled or already running |
| `GET .../{id}/logs?limit=` | Recent runs, newest first |
| `POST/DELETE .../{id}/webhook-secret` | Create or rotate (shown once) / disable the webhook |
| `POST /api/integrations/webhook/{id}` | Public webhook receiver, see above |

## Configuration

```toml
secret_key = "..."                # or LUMTRACKER_SECRET_KEY; see Credentials
previous_secret_keys = []         # key rotation

[integrations]
webhook_max_bytes = 262144
webhook_rate_limit_per_minute = 120
webhook_max_pending = 20
run_timeout_seconds = 1800
log_retention = 100

[scheduler]
run_integrations_interval_minutes = 1
```

## On the media page

Connectors that support it add a "Connected services" panel to a media item's page:
deep links such as "Play in Jellyfin", and availability (for example how many episodes
Sonarr has downloaded). A service that cannot be reached shows a short error instead of
hiding the page. The panel is visible to every signed-in user, so do not point a connector
at an instance whose links should stay private.

