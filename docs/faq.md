# FAQ

**Is there anything besides the container to run?** No. There is no Redis, worker or external
database. Background jobs run inside the same process.

**Which sources are supported?** AniList, MangaDex, Jikan, MangaUpdates ([providers/mangaupdates.md](providers/mangaupdates.md), the latest released chapter of running manga) and the official MyAnimeList API ([providers/mal.md](providers/mal.md)) for anime and manga,
TMDB for movies and series. Each is optional; see [providers/](providers/). Results from
several sources are merged into one entry ([aggregation.md](aggregation.md)).

**Search shows nothing or an error.** Check `GET /api/providers` (or the provider status in the
UI). A provider is disabled with a reason if it needs a key, and a source can be temporarily
down or rate limited. The container needs outbound HTTPS to the provider hosts.

**Movies and series don't appear.** Add a TMDB key ([install.md](install.md)).

**A source (for example Jikan/MyAnimeList) keeps timing out.** Run
`docker exec lumtracker python -m lumtracker.providers.diagnose jikan` and read the log lines
described in [providers/jikan.md](providers/jikan.md#diagnosing-a-source-that-times-out); they
tell apart an unreachable network (connect timeout, often IPv6) from a slow server (read timeout).

**I get no notifications.** Channels are created in the UI and filtered by event and media
type. Use the *test* button on a channel. Only new episodes, chapters, volumes and movies
produce events; a freshly imported back catalogue never does ([notifications.md](notifications.md)).

**Can I import from MyAnimeList or AniList?** Yes: MAL XML, AniList (export file or user name)
and LumTracker's own JSON backup ([import-export.md](import-export.md)).

**Can several people use it?** Yes. Each user has their own library. Admins manage users and
integrations ([auth.md](auth.md)).

**I forgot my password.** Another admin can reset it (`PATCH /api/users/{id}`). If you are the only admin there is no command-line reset yet; restore a backup taken before the password changed, or
remove the users from the SQLite database in the data directory so first-run setup is offered again.

**Stored credentials show an error after a restore.** The `secret.key` (or
`LUMTRACKER_SECRET_KEY`) differs from the one that encrypted them. Restore the matching key, or
re-enter the credentials.

**Do the Sonarr/Radarr/Jellyfin/Plex integrations write to my services?** Only the directions
you enable per instance. Each can import into LumTracker, push progress out, or both, with a
chosen conflict policy ([integrations.md](integrations.md)).

**The data directory is not writable.** Create `./data` as your own user and pass
`PUID`/`PGID` ([docker.md](docker.md)).
