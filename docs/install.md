# Installation guide

LumTracker is one container with one volume. Requirements: Docker with the compose plugin.
Image details, user mapping and the read-only filesystem are covered in [docker.md](docker.md).

## 1. Start it

```sh
git clone https://github.com/JeroenLam/LumTracker.git
cd LumTracker
mkdir -p data
cp .env.example .env     # then edit .env: user id, time zone, API keys
docker compose up -d --build
```

`.env.example` lists every variable the compose file passes through (user id, time zone,
logging, secret key, setup token and the provider keys), each with a comment. `.env` is
git-ignored, so keys stay out of the repository. Empty values mean "not set".

Once images are published you can use `image: ghcr.io/jeroenlam/lumtracker:latest` in
`docker-compose.yml` instead of building (see [releasing.md](releasing.md)).

Open <http://localhost:8000>. The first visit asks you to create the admin account. If the
server is reachable from other machines, set `LUMTRACKER_AUTH__SETUP_TOKEN` first so nobody
else can claim that account.

## 2. Add provider keys (optional)

Anime, manga and books work without any key. AniList, Jikan, MangaDex and MangaUpdates (the latest
released chapter of manga) need none, and neither does Open Library (books). Keys are needed for the
sources below; put them in `.env`:

| Source | Variable | Needed for | Where to get it |
|---|---|---|---|
| TMDB | `LUMTRACKER_PROVIDERS__TMDB__API_KEY` | Movies and series. Without it TMDB stays off | <https://www.themoviedb.org/settings/api> (v3 key or v4 read token) |
| MyAnimeList, official API | `LUMTRACKER_PROVIDERS__MAL__CLIENT_ID` | The `mal` source. Without it that source stays off | <https://myanimelist.net/apiconfig> (Client ID, App Type "other") |
| Steam | none (no key) | Searching the Steam store for computer games. Switch off with `LUMTRACKER_PROVIDERS__STEAM__ENABLED=false` | See [providers/steam.md](providers/steam.md). Check the store's current terms first |
| BoardGameGeek | `LUMTRACKER_PROVIDERS__BGG__TOKEN` | Searching BoardGameGeek for games and the BGG import. Without it those fail with a message, but games can still be added by hand | An access token for the BGG XML API; see [providers/bgg.md](providers/bgg.md). Check BGG's current terms first |
| Google Books | `LUMTRACKER_PROVIDERS__GOOGLEBOOKS__API_KEY` | Optional. Works without a key at a low quota; a key raises it | Google Cloud console: enable the Books API and create an API key; see [providers/googlebooks.md](providers/googlebooks.md) |

Open Library (books) and MangaUpdates need no key and are on by default. You can switch a source
off for yourself under *Settings > Sources*, or for everyone with
`LUMTRACKER_PROVIDERS__<NAME>__ENABLED=false` (for example `LUMTRACKER_PROVIDERS__GOOGLEBOOKS__ENABLED=false`).
Restart with `docker compose up -d` after changing `.env`.

## 3. Put it behind a reverse proxy (optional)

Terminate TLS in the proxy and forward to port 8000. Keep the original `Host` header and set
`LUMTRACKER_AUTH__COOKIE_SECURE=true`.
With the bundled `docker-compose.yml`, also uncomment the matching `LUMTRACKER_AUTH__COOKIE_SECURE`
line there: the compose file only passes these options through once they are uncommented.

Caddy:

```
lum.example.com {
    reverse_proxy lumtracker:8000
}
```

nginx:

```nginx
server {
    server_name lum.example.com;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        client_max_body_size 50m;   # import files
    }
}
```

To let the proxy handle logins (Authelia, Authentik, ...), use proxy mode:
`LUMTRACKER_AUTH__MODE=proxy`, and list the proxy's address in
`LUMTRACKER_AUTH__PROXY_TRUSTED_NETWORKS`. Requests from other addresses are rejected, so
the header cannot be forged. Details in [auth.md](auth.md).

## 4. Back up

Everything lives in `./data`: the SQLite database, `config.toml`, cached images and
`secret.key`. Stop the container (or accept a short pause) and copy the directory:

```sh
docker compose stop lumtracker
tar czf lumtracker-backup-$(date +%F).tar.gz data
docker compose start lumtracker
```

The key file must be in the backup, otherwise stored integration and notification
credentials cannot be decrypted. A portable, human-checkable backup is also available from
the UI (JSON export, see [import-export.md](import-export.md)); it holds your library but not
credentials.

To restore, stop the container, replace `./data` with the backup and start it again.

## 5. Upgrade

```sh
git pull
docker compose up -d --build     # or: docker compose pull && docker compose up -d
```

Database migrations run automatically at startup. Take a backup first. Upgrading from 0.2.0 runs
three additive migrations (games, book columns and `media.source`); the upgrade notes are in
[release-notes/0.3.0.md](release-notes/0.3.0.md#upgrade-notes).

## Connecting other services

Sonarr, Radarr, Jellyfin and Plex are set up under *Integrations* in the UI; see
[integrations.md](integrations.md). If LumTracker and the service run in different compose
projects, put them on a shared Docker network and use the container name as host.
