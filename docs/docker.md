# Running LumTracker with Docker

LumTracker ships as a single self-contained container: the API, the web UI and the
SQLite database all live in one image with no external services.

## Quick start

```sh
git clone https://github.com/JeroenLam/LumTracker.git
cd LumTracker
mkdir -p data
PUID=$(id -u) PGID=$(id -g) TZ=Europe/Amsterdam docker compose up -d --build
```

Open <http://localhost:8000>. The health endpoint is <http://localhost:8000/api/health>.

To use the published image instead of building, uncomment the `image:` line in
`docker-compose.yml` (and remove the `build:` block).

## User, PUID and PGID

The image runs as a non-root user (uid/gid `1000` by default). To match your host user,
set `PUID` and `PGID`; compose passes them as `user: "PUID:PGID"`. The `/data` directory
must be writable by that uid/gid. Put them in a `.env` file next to `docker-compose.yml`
to avoid retyping:

```
PUID=1000
PGID=1000
TZ=Europe/Amsterdam
```

If Docker creates `./data` for you it will be owned by root; create it first
(`mkdir -p data`) as your own user, or `chown` it to the uid/gid you run with.

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `TZ` | `UTC` | Time zone (IANA name, e.g. `Europe/Amsterdam`). |
| `PUID` / `PGID` | `1000` | Compose-only: uid/gid the container runs as. |
| `LUMTRACKER_DATA_DIR` | `/data` | Where the SQLite DB, config and image cache live. |
| `LUMTRACKER_STATIC_DIR` | `/app/static` | Built frontend served by the backend. Rarely changed. |
| `LUMTRACKER_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `LUMTRACKER_LOG_JSON` | `false` | Emit logs as JSON lines. |

## Volumes

| Path | Purpose |
|---|---|
| `/data` | All persistent state. Mount this; nothing else needs to persist. |

## Read-only root filesystem

The image supports `read_only: true`. Only `/data` (volume) and `/tmp` (tmpfs) are
written to, which is what the provided compose file configures. `HOME` points to `/tmp`
and Python bytecode writing is disabled.

## Health check

The image includes a `HEALTHCHECK` that requests `/api/health` using Python (no `curl`
needed). Check it with `docker compose ps` or `docker inspect --format '{{.State.Health.Status}}' lumtracker`.

## Upgrading

```sh
git pull
docker compose up -d --build     # or: docker compose pull && docker compose up -d
```

Back up `./data` first (see below). Database migrations run on startup.

## Backups

Everything is in `./data`. For a consistent copy, stop the container briefly:

```sh
docker compose stop
tar czf lumtracker-backup-$(date +%F).tar.gz data
docker compose start
```

Restore by stopping the container, replacing `./data` with the extracted contents and
starting it again.

## Reverse proxy

LumTracker speaks plain HTTP on port 8000. Put it behind a TLS-terminating proxy
(Caddy, Traefik, nginx) and forward to `lumtracker:8000`; for example with Caddy:

```
tracker.example.com {
    reverse_proxy lumtracker:8000
}
```

LumTracker has no built-in authentication yet, so do not expose it directly to the
internet without an authenticating proxy or VPN.

## Testing the image

`docker/test-image.sh` builds the image and verifies health, non-root execution, a
read-only root FS and data persistence across restarts. It is what CI can run.
