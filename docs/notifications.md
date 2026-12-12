# Notifications

LumTracker listens for `new_unit_available` events from the [scheduler](scheduler.md) and
posts them to the channels you configure. Delivery is best-effort and in-process: a failing
channel is logged and recorded but never blocks the others or the scheduler.

## Configuring channels

In `config.toml` (the URL is a secret, so prefer a file with restricted permissions):

```toml
[[notifications.channels]]
name = "phone"
type = "ntfy"                      # webhook | discord | ntfy
url = "https://ntfy.sh/my-lumtracker-topic"
token = "tk_..."                   # ntfy only, optional bearer token
events = ["new_episode", "new_chapter"]   # also: new_volume, new_movie
media_types = ["anime"]            # empty/omitted = all
title_template = "$title"
message_template = "New $kinds: $labels"

[[notifications.channels]]
name = "discord"
type = "discord"
url = "https://discord.com/api/webhooks/..."
```

Set `rules_only = true` on a channel to keep it out of the broadcast so it only receives events
through [automation](automation.md) rules.

Names must be unique and match `[A-Za-z0-9_.-]{1,64}`. `notifications.timeout_seconds`
(default 10) bounds each delivery.

| Type | What is sent |
| --- | --- |
| `webhook` | `POST` JSON: `event`, `title`, `message`, `media {id,type,title}`, `unit_kind`, `unit_numbers`, `unit_seasons` (parallel to `unit_numbers`, `[]` when unknown), `detected_at` |
| `discord` | `POST {"content": "**title**\nmessage"}` (truncated to 2000 characters) |
| `ntfy` | `POST` message body with a `Title` header, `Authorization: Bearer` if `token` is set |

## Templates

`$title`, `$kind`, `$kinds` (pluralised by count), `$count`, `$numbers` (`1-3` for a
contiguous run, `1, 4, 7` otherwise), `$labels` (like `$numbers` but with the season for
series: `S2E1-3`, `S1E8, S2E1-2`; identical to `$numbers` when the units have no season, so
it is the default), `$first`, `$last`, `$media_type`, `$media_id`. Unknown
`$names` are left as written instead of failing, and `$$` is a literal `$`.

## Admin API

* `GET /api/notifications/channels`: channels with delivery counters and the last error. The
  URL is **never** returned, only its host.
* `POST /api/notifications/channels/{name}/test`: sends a clearly labelled sample through one
  channel, ignoring its filters and `enabled` flag. `502` if delivery fails.

## Secrets

URLs and tokens are `SecretStr`s (hidden from reprs). The HTTP client's own request logging
is silenced below `WARNING` application-wide, because it prints full URLs, and webhook URLs
usually embed their credential.

## Not yet available

A "finished airing" notification needs the scheduler to emit a status-change event; only new
episodes, chapters, volumes and movies are announced today.
