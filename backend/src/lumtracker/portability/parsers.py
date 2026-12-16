"""Parsers turning uploads into :class:`ParsedImport` (no database, no network).

* MAL XML export (anime and manga list formats) is read with ``defusedxml``: any DTD or
  entity declaration is rejected, which closes XXE and "billion laughs" attacks. The tree is
  consumed incrementally so memory stays bounded.
* AniList JSON (a GraphQL ``MediaListCollection`` response, or a plain list of entries).
* The native JSON backup.

All parsers accept gzip-compressed input; decompression is capped.
"""

from __future__ import annotations

import io
import json
import zlib
from collections.abc import Mapping
from datetime import date
from typing import Any
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import iterparse
from pydantic import ValidationError

from lumtracker.media_api.manual import ISBN_KEYS, ManualBookIn
from lumtracker.models import LibraryStatus, MediaType
from lumtracker.portability import limits
from lumtracker.portability.schemas import (
    BACKUP_FORMAT,
    BACKUP_VERSION,
    BackupDocument,
    BackupGames,
    ExternalRef,
    ImportItem,
    ImportSource,
    ParsedGroup,
    ParsedImport,
    RejectedItem,
    UnitMark,
)

_GZIP_MAGIC = b"\x1f\x8b"


class ImportParseError(Exception):
    """The upload is not a valid document of the claimed kind."""


class ImportTooLarge(ImportParseError):  # noqa: N818  (a limit, not an "error" by name)
    """The upload, its decompressed form or its entry count exceeds a limit."""


def decode_upload(data: bytes) -> bytes:
    """Return the document bytes, transparently gunzipping with a decompressed-size cap."""
    if len(data) > limits.MAX_UPLOAD_BYTES:
        raise ImportTooLarge(f"upload exceeds {limits.MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    if not data.startswith(_GZIP_MAGIC):
        return data
    cap = limits.MAX_DECOMPRESSED_BYTES
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = decompressor.decompress(data, cap + 1)
        if len(out) > cap or decompressor.unconsumed_tail:
            raise ImportTooLarge(f"decompressed document exceeds {cap // (1024 * 1024)} MB")
        if not decompressor.eof:
            raise ImportParseError("truncated gzip stream")
    except zlib.error as exc:
        raise ImportParseError("invalid gzip data") from exc
    return out


def _check_count(count: int) -> None:
    if count > limits.MAX_ENTRIES:
        raise ImportTooLarge(f"more than {limits.MAX_ENTRIES} entries")


# --- MyAnimeList XML ---------------------------------------------------------------------------

_MAL_STATUS = {
    "1": LibraryStatus.CURRENT,
    "watching": LibraryStatus.CURRENT,
    "reading": LibraryStatus.CURRENT,
    "2": LibraryStatus.COMPLETED,
    "completed": LibraryStatus.COMPLETED,
    "3": LibraryStatus.PAUSED,
    "on-hold": LibraryStatus.PAUSED,
    "onhold": LibraryStatus.PAUSED,
    "on hold": LibraryStatus.PAUSED,
    "4": LibraryStatus.DROPPED,
    "dropped": LibraryStatus.DROPPED,
    "6": LibraryStatus.PLANNING,
    "plan to watch": LibraryStatus.PLANNING,
    "plantowatch": LibraryStatus.PLANNING,
    "plan to read": LibraryStatus.PLANNING,
    "plantoread": LibraryStatus.PLANNING,
}


def _text(element: Element, name: str) -> str:
    return (element.findtext(name) or "").strip()


def _int(raw: str, default: int = 0) -> int:
    try:
        return max(int(float(raw)), 0)
    except ValueError:
        return default


def _mal_date(raw: str, label: str, warnings: list[str]) -> date | None:
    """``YYYY-MM-DD``; MAL uses zeros for "unknown" (also partially, e.g. ``2020-00-00``)."""
    if not raw or raw.startswith("0000"):
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        warnings.append(f"ignored {label} {raw!r}")
        return None


def _mal_item(index: int, element: Element) -> ImportItem | RejectedItem:
    is_anime = element.tag == "anime"
    media_type = MediaType.ANIME if is_anime else MediaType.MANGA
    prefix = "anime" if is_anime else "manga"
    title = _text(element, "series_title") if is_anime else _text(element, "manga_title")
    title = title or "(untitled)"
    raw_id = _text(element, "series_animedb_id" if is_anime else "manga_mangadb_id")
    if not raw_id.isdigit() or int(raw_id) <= 0:
        return RejectedItem(index, title, media_type, f"missing or invalid {prefix} id {raw_id!r}")

    warnings: list[str] = []
    raw_status = _text(element, "my_status")
    status = _MAL_STATUS.get(raw_status.lower())
    if status is None:
        warnings.append(f"unknown status {raw_status!r}, imported as planning")
        status = LibraryStatus.PLANNING
    rewatching = _text(element, "my_rewatching" if is_anime else "my_rereading")
    if rewatching == "1" and status is LibraryStatus.CURRENT:
        status = LibraryStatus.REPEATING

    raw_score = _int(_text(element, "my_score"))
    score = min(raw_score, 10) * 10 or None
    if raw_score > 10:
        warnings.append(f"score {raw_score} is above 10, clamped")
    progress = _int(_text(element, "my_watched_episodes" if is_anime else "my_read_chapters"))
    volumes = None if is_anime else _int(_text(element, "my_read_volumes"))
    repeat = _int(_text(element, "my_times_watched" if is_anime else "my_times_read"))
    started = _mal_date(_text(element, "my_start_date"), "start date", warnings)
    finished = _mal_date(_text(element, "my_finish_date"), "finish date", warnings)
    return ImportItem(
        index=index,
        media_type=media_type,
        title=title,
        refs=(ExternalRef("mal", raw_id),),
        status=status,
        score=score,
        progress=progress,
        progress_volumes=volumes,
        repeat_count=repeat,
        started_on=started,
        completed_on=finished,
        notes=_text(element, "my_comments") or None,
        warnings=warnings,
    )


def parse_mal_xml(data: bytes) -> ParsedImport:
    """Parse a MyAnimeList export (anime or manga list) into import items.

    DTDs and entities are rejected outright (not merely limited).
    """
    raw = decode_upload(data)
    parsed = ParsedImport(ImportSource.MAL)
    depth = 0
    seen_root = False
    count = 0
    try:
        for event, element in iterparse(io.BytesIO(raw), events=("start", "end"), forbid_dtd=True):
            if event == "start":
                depth += 1
                if depth == 1:
                    if element.tag != "myanimelist":
                        raise ImportParseError(
                            "not a MyAnimeList export (root is not <myanimelist>)"
                        )
                    seen_root = True
                continue
            if depth == 2 and element.tag in ("anime", "manga"):
                count += 1
                _check_count(count)
                result = _mal_item(count - 1, element)
                if isinstance(result, ImportItem):
                    parsed.items.append(result)
                else:
                    parsed.rejected.append(result)
            if depth == 2:
                element.clear()
            depth -= 1
    except DefusedXmlException as exc:
        raise ImportParseError("XML with DTDs or entities is not accepted") from exc
    except ParseError as exc:
        raise ImportParseError(f"invalid XML: {exc}") from exc
    if not seen_root:  # pragma: no cover  (expat reports empty input as a ParseError)
        raise ImportParseError("empty document")
    return parsed


# --- AniList -----------------------------------------------------------------------------------

_ANILIST_STATUS = {
    "CURRENT": LibraryStatus.CURRENT,
    "PLANNING": LibraryStatus.PLANNING,
    "COMPLETED": LibraryStatus.COMPLETED,
    "DROPPED": LibraryStatus.DROPPED,
    "PAUSED": LibraryStatus.PAUSED,
    "REPEATING": LibraryStatus.REPEATING,
}
_ANILIST_TYPE = {"ANIME": MediaType.ANIME, "MANGA": MediaType.MANGA}
#: AniList's own conversion of the three-smiley format to 0-100.
_SMILEY = {1: 35, 2: 60, 3: 85}


def anilist_score(raw: Any, score_format: str | None) -> int | None:
    """Normalise an AniList score (in the user's ``score_format``) to 0-100; 0 means unscored."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    fmt = (score_format or "").upper()
    if not fmt:  # unknown: 0-10 scales are far more common in hand-made exports than 100
        fmt = "POINT_10_DECIMAL" if value <= 10 else "POINT_100"
    if fmt == "POINT_3":
        return _SMILEY.get(round(value), 85 if value > 3 else 35)
    factor = {"POINT_100": 1, "POINT_10_DECIMAL": 10, "POINT_10": 10, "POINT_5": 20}.get(fmt, 1)
    return min(round(value * factor), 100)


def _anilist_date(raw: Any, label: str, warnings: list[str]) -> date | None:
    if not isinstance(raw, Mapping) or not any(raw.get(k) for k in ("year", "month", "day")):
        return None
    try:
        return date(int(raw["year"]), int(raw["month"]), int(raw["day"]))
    except (KeyError, TypeError, ValueError):
        warnings.append(f"ignored incomplete {label}")
        return None


def _anilist_title(media: Mapping[str, Any]) -> str:
    names = media.get("title")
    if isinstance(names, Mapping):
        for key in ("romaji", "english", "native"):
            if names.get(key):
                return str(names[key])
    return str(names) if isinstance(names, str) and names else "(untitled)"


def _anilist_int(value: Any) -> int:
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _anilist_item(
    index: int, entry: Any, default_type: MediaType | None, score_format: str | None
) -> ImportItem | RejectedItem:
    if not isinstance(entry, Mapping):
        return RejectedItem(index, "(unknown)", None, "entry is not an object")
    media = entry.get("media")
    media = media if isinstance(media, Mapping) else {}
    title = _anilist_title(media)
    media_type = _ANILIST_TYPE.get(str(media.get("type") or "").upper()) or default_type
    if media_type is None:
        return RejectedItem(index, title, None, "cannot tell anime from manga")
    anilist_id = media.get("id", entry.get("mediaId"))
    try:
        anilist_id = int(anilist_id)
    except (TypeError, ValueError):
        anilist_id = 0
    if anilist_id <= 0:
        return RejectedItem(index, title, media_type, "missing AniList media id")

    warnings: list[str] = []
    status = _ANILIST_STATUS.get(str(entry.get("status") or "").upper())
    if status is None:
        warnings.append(f"unknown status {entry.get('status')!r}, imported as planning")
        status = LibraryStatus.PLANNING
    refs = [ExternalRef("anilist", str(anilist_id))]
    try:
        mal_id = int(media.get("idMal") or 0)
    except (TypeError, ValueError):
        mal_id = 0
    if mal_id > 0:
        refs.append(ExternalRef("mal", str(mal_id)))
    volumes = entry.get("progressVolumes")
    notes = entry.get("notes")
    return ImportItem(
        index=index,
        media_type=media_type,
        title=title,
        refs=tuple(refs),
        status=status,
        score=anilist_score(entry.get("score"), score_format),
        progress=_anilist_int(entry.get("progress")),
        progress_volumes=_anilist_int(volumes) if volumes is not None else None,
        repeat_count=_anilist_int(entry.get("repeat")),
        started_on=_anilist_date(entry.get("startedAt"), "start date", warnings),
        completed_on=_anilist_date(entry.get("completedAt"), "completion date", warnings),
        notes=str(notes).strip() or None if notes else None,
        warnings=warnings,
    )


def _load_json(data: bytes) -> Any:
    raw = decode_upload(data)
    try:
        return json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ImportParseError("not valid JSON") from exc


def _entry_lists(root: Any) -> tuple[list[Any], MediaType | None, str | None]:
    """Locate the entries in the supported AniList shapes.

    Returns ``(entries, default media type, score format)``.
    """
    if isinstance(root, list):
        return root, None, None
    if not isinstance(root, Mapping):
        raise ImportParseError("unrecognised AniList document")
    data = root.get("data")
    if isinstance(data, Mapping):
        root = data
    collection = root.get("MediaListCollection")
    if isinstance(collection, Mapping):
        root = collection
    user = root.get("user")
    options = user.get("mediaListOptions") if isinstance(user, Mapping) else None
    fmt = options.get("scoreFormat") if isinstance(options, Mapping) else None
    fmt = fmt or root.get("scoreFormat")
    default_type = _ANILIST_TYPE.get(str(root.get("type") or "").upper())
    entries: list[Any] = []
    if isinstance(root.get("lists"), list):
        for lst in root["lists"]:
            if isinstance(lst, Mapping) and not lst.get("isCustomList"):
                entries.extend(lst.get("entries") or [])
    elif isinstance(root.get("entries"), list):
        entries = root["entries"]
    else:
        raise ImportParseError("no AniList entries found (expected 'lists' or 'entries')")
    return entries, default_type, str(fmt) if fmt else None


def parse_anilist(
    document: Any, *, score_format: str | None = None, default_type: MediaType | None = None
) -> ParsedImport:
    """Parse an already decoded AniList document (file contents or API response)."""
    entries, doc_type, doc_format = _entry_lists(document)
    _check_count(len(entries))
    fmt = score_format or doc_format
    parsed = ParsedImport(ImportSource.ANILIST)
    if fmt is None:
        parsed.warnings.append("no score format in the file; scores were assumed to be 0-10")
    seen: dict[tuple[MediaType, str], int] = {}
    for index, entry in enumerate(entries):
        result = _anilist_item(index, entry, default_type or doc_type, fmt)
        if isinstance(result, RejectedItem):
            parsed.rejected.append(result)
            continue
        key = (result.media_type, result.refs[0].external_id)
        if key in seen:  # custom lists repeat entries; the first occurrence wins
            continue
        seen[key] = index
        parsed.items.append(result)
    return parsed


def parse_anilist_file(data: bytes) -> ParsedImport:
    """Parse an uploaded AniList JSON export."""
    return parse_anilist(_load_json(data))


# --- native backup -----------------------------------------------------------------------------


def _manual_book(media: Any) -> dict[str, Any] | None:
    """The ``ManualBookIn`` fields of a book added by hand, or ``None`` (not manual / invalid)."""
    if media.source != "manual" or media.book is None or media.media_type != MediaType.BOOK:
        return None
    isbns = {i.provider: i.external_id for i in media.external_ids if i.provider in ISBN_KEYS}
    fields = {"title": media.title, **media.book.model_dump(), **isbns}
    try:
        ManualBookIn.model_validate(fields)
    except ValidationError:
        return None  # an invalid manual book stays unmatched rather than failing the import
    return fields


def backup_item(index: int, entry: Any) -> ImportItem:
    """Convert a validated backup entry into an import item (an exact restore)."""
    refs = tuple(
        ExternalRef(i.provider.lower(), i.external_id)
        for i in entry.media.external_ids
        if i.media_type == entry.media.media_type
    )
    return ImportItem(
        index=index,
        media_type=entry.media.media_type,
        title=entry.media.title,
        refs=refs,
        manual_book=_manual_book(entry.media),
        status=entry.status,
        score=entry.score,
        progress=entry.progress,
        progress_volumes=entry.progress_volumes,
        repeat_count=entry.repeat_count,
        started_on=entry.started_on,
        completed_on=entry.completed_on,
        notes=entry.notes,
        completed_units=tuple(
            UnitMark(u.kind, u.season_number, u.number, u.source, u.completed_at)
            for u in entry.completed_units
        ),
        season_scores=tuple((x.season_number, x.score) for x in entry.season_scores),
        exact=True,
    )


def parse_backup(data: bytes) -> ParsedImport:
    """Parse a LumTracker backup document."""
    document = _load_json(data)
    if not isinstance(document, Mapping) or document.get("format") != BACKUP_FORMAT:
        raise ImportParseError("not a LumTracker backup (missing format marker)")
    version = document.get("version")
    if not isinstance(version, int) or version < 1 or version > BACKUP_VERSION:
        raise ImportParseError(f"unsupported backup version {version!r}")
    entries = document.get("entries")
    if isinstance(entries, list):
        _check_count(len(entries))
    try:
        backup = BackupDocument.model_validate(document)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise ImportParseError(f"invalid backup at {where}: {first['msg']}") from exc
    parsed = ParsedImport(ImportSource.BACKUP)
    parsed.items = [backup_item(i, e) for i, e in enumerate(backup.entries)]
    count = len(backup.entries)
    for g, group in enumerate(backup.groups):
        indexes = [m.entry_index for m in group.members]
        if group.cover_entry_index is not None:
            indexes.append(group.cover_entry_index)
        if any(i >= count for i in indexes):
            raise ImportParseError(f"invalid backup at groups.{g}: refers to a missing entry")
        parsed.groups.append(
            ParsedGroup(
                group.name,
                tuple((m.entry_index, m.label) for m in group.members),
                group.cover_entry_index,
            )
        )
    if backup.games is not None:
        _check_games(backup.games)
        parsed.games = backup.games
    return parsed


def _check_games(games: BackupGames) -> None:
    """Size limits and unique keys of the Games section (references are checked on restore)."""
    for rows in (games.games, games.players, games.groups, games.plays):
        _check_count(len(rows))
    for name, keys in (
        ("games", [g.key for g in games.games]),
        ("players", [p.key for p in games.players]),
        ("groups", [g.key for g in games.groups]),
    ):
        seen: set[str] = set()
        for index, key in enumerate(keys):
            if key in seen:
                raise ImportParseError(f"invalid backup at games.{name}.{index}: duplicate key")
            seen.add(key)
