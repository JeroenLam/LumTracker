# Automation

Rules that react to a new episode or chapter of something you track. They sit on the same
`new_unit_available` event as [notifications](notifications.md): the
[scheduler](scheduler.md) publishes it exactly once per new unit, and the automation service
subscribes to it.

Everything here is **off by default**. A rule you create does nothing until you enable it,
and the UI and API create rules switched off.

## Rules

A rule belongs to one user and has:

| Field | Meaning |
| --- | --- |
| `media_id` | Empty: every item you are *watching* (library status `current` or `repeating`). Set: that one item, as long as it is in your library (any status). |
| `notify` | Action: send a notification (see below). |
| `search` | Action: ask your Sonarr/Radarr instances to search for the new unit(s). |
| `enabled` | Off until switched on. |

Manage them under **Automation** in the UI ([ui](#ui)) or with the API:

| Endpoint | Does |
| --- | --- |
| `GET /api/automation/rules` | Your rules with outcome counters and the last error. |
| `POST /api/automation/rules` | Create (disabled unless `enabled: true`). |
| `PATCH /api/automation/rules/{id}` | Change name, actions or `enabled`. |
| `DELETE /api/automation/rules/{id}` | Delete the rule and its history. |

Rules are private to their owner (another user's rule answers 404).

## Actions

### Notify

Sends the event to the notification channels marked `rules_only = true`:

```toml
[[notifications.channels]]
name = "phone"
type = "ntfy"
url = "https://ntfy.sh/my-topic"
rules_only = true     # receives events only through automation rules
```

A normal channel (without `rules_only`) already receives **every** matching event, so using
it for the rule action would duplicate messages. With no `rules_only` channel the action is
recorded as `skipped`. Channel filters (`events`, `media_types`) still apply. Notifications
go to channels, which are global, so if several users have a matching `notify` rule the event
is sent once.

### Search

Asks every enabled instance of **your** search-capable integrations to look for the new
units now (the new episodes are searched rather than waiting for the next RSS sync):

* **Sonarr**: finds the series (TVDB/TMDB id, or an exact unique title for anime), maps the
  event's season/number pairs to episode ids and queues one `EpisodeSearch` command
  (`SonarrIntegration.search_episode`).
* **Radarr**: queues `MoviesSearch` for the movie.

An instance that does not handle the media type is ignored. If your series is not in Sonarr,
or Sonarr does not list the episode yet, that is a recorded failure (the item must be added
to Sonarr first, see [sonarr.md](integrations/sonarr.md)). Several rules of one user never
search twice for the same event.

Connector authors: declare `Capabilities(supports_search=True)` and implement
`search_units(media, units)` (see [writing-an-integration.md](writing-an-integration.md)).

## Guarantees

* **Exactly once.** Before an action runs, a row `(rule, unit, action)` is claimed in
  `automation_run` under a unique constraint. A replayed, duplicated or concurrent event
  finds the row and does nothing. A failed action is recorded (`failed` plus the reason) and
  is **not retried**: at most once is the price of never searching or notifying twice.
* **Never blocks the bus.** The handler only schedules a background task, so a slow Sonarr
  cannot delay the scheduler or other subscribers. Search calls have a 20 s timeout; errors
  are caught, logged with credentials redacted, and stored on the run.
* **Isolated.** One failing rule, action or instance never stops the others.
* **Scoped.** A rule fires only for its owner's library, and only for active users.

Run statuses: `ok`, `failed`, `skipped` (nothing to do: no instance, no `rules_only`
channel, media gone) and `running` (claimed; stays if the process died mid-action).

## UI

The *Automation* tab of Settings (`/settings/automation`; `/automation` redirects there) lists your rules (scope, actions, on/off, succeeded/failed counts, last error),
lets you switch them on and off, toggle their actions, delete them (second click to confirm)
and add a rule for every item you watch or for one library item by media id. See
[frontend.md](frontend.md). Code: `src/pages/AutomationPage.tsx`, `src/features/automation/`.

## Code map

* `models/automation.py`, migration `0008_automation.py`: `automation_rule`, `automation_run`.
* `automation/service.py`: matching, claiming, actions. `automation/router.py`: the API.
* `integrations/engine.py` `SyncEngine.search`, `integrations/connectors/_arr.py`
  `ArrClient.command`, `search_units`.
* Tests: `tests/test_automation.py`, `tests/test_automation_api.py` (fake Servarr and webhook
  transports, no real network).
