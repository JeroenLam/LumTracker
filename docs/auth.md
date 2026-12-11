# Authentication

LumTracker is secure by default: **every endpoint requires authentication unless it is
explicitly marked `@public`**. The check is an app-wide FastAPI dependency
(`lumtracker.auth.deps.authenticate`), so a new route cannot be exposed by forgetting to
protect it. A test enumerates every registered route and fails if an unmarked one answers
anonymous callers.

Public endpoints: `GET /api/health`, `GET /api/version`, `GET /api/auth/status`,
`POST /api/auth/setup`, `POST /api/auth/login`, `POST /api/integrations/webhook/{instance_id}`
(authenticated by its own per-instance secret, see [integrations.md](integrations.md#webhooks)),
and the static SPA shell.

## Modes

Set with `LUMTRACKER_AUTH__MODE`.

| Mode | Use when | Credentials |
| --- | --- | --- |
| `local` (default) | Stand-alone install | Username + password, session cookie |
| `proxy` | Behind Authelia, Authentik, oauth2-proxy, Tailscale serve… | Trusted reverse-proxy header |

API keys work in both modes.

### Local mode

1. On first start no account exists. `GET /api/auth/status` reports `setup_required: true`
   and `POST /api/auth/setup` creates the first (admin) account and signs it in. It works
   exactly once; later calls get `409`.
   If the instance is reachable from the internet before you get to it, set
   `LUMTRACKER_AUTH__SETUP_TOKEN` and supply it as `setup_token` in the setup request.
2. Sessions are opaque random tokens in an `HttpOnly`, `SameSite=Lax` cookie
   (`Secure` automatically over HTTPS, or force with `LUMTRACKER_AUTH__COOKIE_SECURE`).
   Only a SHA-256 hash is stored, so a database leak does not leak live sessions.
   Sessions expire after `session_ttl_days` (default 30). Expired rows are purged on login.
3. Passwords are hashed with Argon2id (rehashed transparently when parameters are raised),
   with a minimum length (`min_password_length`, default 10). Unknown users cost the same
   hashing time as wrong passwords, so response timing does not reveal accounts, and the
   error message is identical.
4. Failed logins are throttled in memory per `(username, client address)`:
   `login_max_failures` failures within `login_window_minutes` give `429` with `Retry-After`.
   A successful login clears the counter. The counter resets on restart.
5. Changing a password signs out every *other* session. An admin resetting or deactivating
   a user signs that user out everywhere.

### CSRF

State-changing requests authenticated by **cookie** must be same-origin: a browser-supplied
`Sec-Fetch-Site: cross-site` or an `Origin` that does not match the request host is
rejected with `403`. API-key requests are not cookie-based and are exempt.

### Proxy mode

The user name is taken from `proxy_header` (default `Remote-User`) **only when the TCP peer
is inside `proxy_trusted_networks`** (CIDR list). An empty list trusts nobody, so a
misconfigured instance fails closed rather than letting anyone forge the header. Entries
that do not parse never grant trust. Local login, setup and password change are disabled;
session cookies are ignored.

Users are created on first sight (`proxy_auto_create`, default on) without a password.
Names listed in `proxy_admins` become admins.

```yaml
environment:
  LUMTRACKER_AUTH__MODE: proxy
  LUMTRACKER_AUTH__PROXY_TRUSTED_NETWORKS: '["172.18.0.0/16"]'
  LUMTRACKER_AUTH__PROXY_ADMINS: '["jeroen"]'
```

Make sure the proxy strips any client-supplied copy of the header, and that LumTracker is
not reachable except through it.

## API keys

`POST /api/auth/keys {"name": "...", "expires_at": null}` returns the token **once**
(`lt_…`); only its hash and a short prefix are stored. Send it as
`Authorization: Bearer lt_…` or `X-Api-Key: lt_…`. Keys act with the owner's privileges and
can be listed and revoked (`GET/DELETE /api/auth/keys`). A supplied-but-invalid key is a
`401`; it never falls back to a cookie. This is how Sonarr/Radarr/Jellyfin/Plex
integrations will call in.

## Users

Admin-only: `GET/POST /api/users`, `PATCH/DELETE /api/users/{id}`. The last active admin
cannot be demoted, deactivated or deleted, and nobody can delete themselves. Deleting a user
cascades to their sessions, keys and library.

## Adding an endpoint

Nothing to do: it is protected. Use `Depends(current_user)` to get the caller, or
`require_admin`. Mark with `@public` (placed *below* the route decorator is fine) only if it
must be reachable anonymously, and add it to the allow-list in
`tests/test_auth.py::test_public_routes_are_exactly_the_expected_ones`.
