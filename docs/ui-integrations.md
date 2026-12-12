# Integrations UI

`/settings/integrations` (the *Integrations* tab of [Settings](ui-settings.md#tabs); administrators
only: the tab is hidden for everyone else and opening the URL redirects non-admins to
`/settings/general`). Backend behaviour:
[integrations.md](integrations.md).

* **List**: one card per instance with name, connector, status badge (`success`, `partial`,
  `failed`, `running`, `never run`), direction, conflict policy, interval, last run time and
  summary, the last error and (when enabled) the webhook path. While a run is in progress the
  list polls every 1.5 s.
* **Add integration**: pick a connector; the form is generated from the connector's config
  description (`GET /api/integrations`): text, number (with min/max), checkbox and select
  inputs, with **secret fields as password inputs**. Direction choices are limited to what the
  connector supports. Conflict policy and interval (empty = manual only; minimum 5). After
  creating an instance with a webhook, a banner shows the secret **once**.
* **Edit**: secret inputs are empty with the placeholder "Leave blank to keep the current
  value"; blanks are not sent. Connector type cannot change.
* **Actions**: Run now, Test connection (inline result, plus any details the connector reports, e.g. Sonarr's root folders and profile ids), View log (per-run summary, error and
  failed items), Disable/Enable, New webhook secret, Delete (needs a second click on
  *Confirm delete*).

Code: `src/pages/IntegrationsPage.tsx`, `src/features/integrations/` (`api.ts` hooks,
`InstanceForm`, `InstanceCard`, `labels.ts`). Tests use `mockApi`; see
`integrations.test.tsx`.
