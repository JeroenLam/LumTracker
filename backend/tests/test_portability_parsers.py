"""Import parsers: MAL XML, AniList JSON and the native backup (pure, no database)."""

from __future__ import annotations

import gzip
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lumtracker.models import LibraryStatus, MediaType
from lumtracker.portability import limits
from lumtracker.portability.parsers import (
    ImportParseError,
    ImportTooLarge,
    anilist_score,
    decode_upload,
    parse_anilist,
    parse_anilist_file,
    parse_backup,
    parse_mal_xml,
)
from lumtracker.portability.schemas import ExternalRef, ImportSource

FIXTURES = Path(__file__).parent / "fixtures" / "portability"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


# --- MAL XML -----------------------------------------------------------------------------------


def test_mal_anime_fields() -> None:
    parsed = parse_mal_xml(fixture("mal_anime.xml"))
    assert parsed.source is ImportSource.MAL
    assert parsed.total == 7 and len(parsed.items) == 6 and len(parsed.rejected) == 1
    bebop, frieren, steins, eva, fma, odd = parsed.items
    assert bebop.media_type is MediaType.ANIME and bebop.title == "Cowboy Bebop"
    assert bebop.refs == (ExternalRef("mal", "1"),)
    assert bebop.status is LibraryStatus.COMPLETED and bebop.score == 100
    assert bebop.progress == 26 and bebop.repeat_count == 2 and bebop.progress_volumes is None
    assert bebop.started_on == date(2019, 3, 2) and bebop.completed_on == date(2019, 4, 11)
    assert bebop.notes == "Space cowboys & jazz" and not bebop.exact
    assert frieren.status is LibraryStatus.CURRENT and frieren.score is None
    assert frieren.completed_on is None and frieren.notes is None  # 0000-00-00 and ""
    assert steins.status is LibraryStatus.DROPPED and steins.score == 80
    assert eva.status is LibraryStatus.REPEATING and eva.started_on is None
    assert fma.status is LibraryStatus.PLANNING
    assert odd.status is LibraryStatus.PLANNING and odd.score == 100
    assert any("unknown status" in w for w in odd.warnings)
    assert any("above 10" in w for w in odd.warnings)
    assert any("start date" in w for w in odd.warnings)
    rejected = parsed.rejected[0]
    assert rejected.title == "Broken Entry" and "invalid anime id" in rejected.reason
    assert [i.index for i in parsed.items] == [0, 1, 2, 3, 4, 6] and rejected.index == 5


def test_mal_manga_fields() -> None:
    parsed = parse_mal_xml(fixture("mal_manga.xml"))
    berserk, one_piece, monster = parsed.items
    assert berserk.media_type is MediaType.MANGA and berserk.refs == (ExternalRef("mal", "2"),)
    assert berserk.progress == 364 and berserk.progress_volumes == 41 and berserk.score == 90
    assert berserk.repeat_count == 1 and berserk.status is LibraryStatus.COMPLETED
    assert one_piece.status is LibraryStatus.CURRENT and one_piece.progress_volumes == 100
    assert monster.status is LibraryStatus.PAUSED and monster.score == 80


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1", LibraryStatus.CURRENT),
        ("2", LibraryStatus.COMPLETED),
        ("3", LibraryStatus.PAUSED),
        ("4", LibraryStatus.DROPPED),
        ("6", LibraryStatus.PLANNING),
        ("Plan to Read", LibraryStatus.PLANNING),
        ("on-hold", LibraryStatus.PAUSED),
    ],
)
def test_mal_numeric_and_text_statuses(raw: str, expected: LibraryStatus) -> None:
    xml = (
        "<myanimelist><manga><manga_mangadb_id>5</manga_mangadb_id>"
        f"<my_status>{raw}</my_status></manga></myanimelist>"
    )
    item = parse_mal_xml(xml.encode()).items[0]
    assert item.status is expected and item.title == "(untitled)" and not item.warnings


def test_mal_gzip_upload() -> None:
    packed = gzip.compress(fixture("mal_anime.xml"))
    assert len(parse_mal_xml(packed).items) == 6


def test_mal_wrong_root_and_garbage() -> None:
    with pytest.raises(ImportParseError, match="not a MyAnimeList"):
        parse_mal_xml(b"<other/>")
    with pytest.raises(ImportParseError, match="invalid XML"):
        parse_mal_xml(b"<myanimelist><anime>")
    with pytest.raises(ImportParseError, match="invalid XML"):
        parse_mal_xml(b"")


XXE = b"""<?xml version="1.0"?>
<!DOCTYPE myanimelist [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<myanimelist><anime><series_animedb_id>1</series_animedb_id>
<series_title>&xxe;</series_title></anime></myanimelist>"""

BOMB = b"""<?xml version="1.0"?>
<!DOCTYPE myanimelist [
 <!ENTITY a "aaaaaaaaaa">
 <!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">
 <!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">
 <!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;">
]>
<myanimelist><anime><series_animedb_id>1</series_animedb_id>
<series_title>&d;</series_title></anime></myanimelist>"""

PLAIN_DTD = b"""<?xml version="1.0"?>
<!DOCTYPE myanimelist [<!ELEMENT myanimelist ANY>]>
<myanimelist/>"""


@pytest.mark.parametrize("payload", [XXE, BOMB, PLAIN_DTD], ids=["xxe", "bomb", "dtd"])
def test_mal_rejects_dtds_and_entities(payload: bytes) -> None:
    with pytest.raises(ImportParseError, match="DTDs or entities"):
        parse_mal_xml(payload)


def test_mal_rejects_a_gzipped_attack_too() -> None:
    with pytest.raises(ImportParseError, match="DTDs or entities"):
        parse_mal_xml(gzip.compress(BOMB))


def test_size_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "MAX_UPLOAD_BYTES", 100)
    with pytest.raises(ImportTooLarge, match="exceeds"):
        parse_mal_xml(fixture("mal_anime.xml"))


def test_gzip_bomb_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    packed = gzip.compress(b"<myanimelist>" + b" " * 10_000_000 + b"</myanimelist>")
    assert len(packed) < 20_000
    monkeypatch.setattr(limits, "MAX_DECOMPRESSED_BYTES", 1_000_000)
    with pytest.raises(ImportTooLarge, match="decompressed"):
        parse_mal_xml(packed)


def test_bad_gzip(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ImportParseError, match="invalid gzip"):
        decode_upload(b"\x1f\x8b" + b"not really gzip")
    with pytest.raises(ImportParseError, match="truncated"):
        decode_upload(gzip.compress(b"x" * 1000)[:-12])


def test_entry_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "MAX_ENTRIES", 3)
    with pytest.raises(ImportTooLarge, match="more than 3 entries"):
        parse_mal_xml(fixture("mal_anime.xml"))
    with pytest.raises(ImportTooLarge, match="more than 3 entries"):
        parse_anilist({"entries": [{}] * 4})
    with pytest.raises(ImportTooLarge, match="more than 3 entries"):
        parse_backup(
            json.dumps(
                {
                    "format": "lumtracker-backup",
                    "version": 1,
                    "exported_at": "x",
                    "entries": [1] * 4,
                }
            ).encode()
        )


# --- AniList -----------------------------------------------------------------------------------


def test_anilist_export_file() -> None:
    parsed = parse_anilist_file(fixture("anilist_export.json"))
    assert parsed.source is ImportSource.ANILIST and not parsed.warnings
    frieren, bebop, berserk, no_mal, mystery = parsed.items  # custom list skipped
    assert frieren.refs == (ExternalRef("anilist", "154587"), ExternalRef("mal", "52991"))
    assert frieren.title == "Sousou no Frieren" and frieren.score == 80
    assert frieren.status is LibraryStatus.CURRENT and frieren.progress == 12
    assert frieren.started_on == date(2023, 10, 2) and frieren.completed_on is None
    assert frieren.notes == "Great so far" and frieren.progress_volumes is None
    assert (
        bebop.repeat_count == 1 and bebop.completed_on == date(2019, 4, 11) and bebop.score == 100
    )
    assert berserk.media_type is MediaType.MANGA and berserk.progress_volumes == 41
    assert berserk.notes is None
    assert no_mal.refs == (ExternalRef("anilist", "9999"),) and no_mal.score is None
    assert no_mal.title == "No MAL Id" and no_mal.started_on is None
    assert any("incomplete start date" in w for w in no_mal.warnings)
    assert mystery.status is LibraryStatus.PLANNING and mystery.warnings
    reasons = sorted(r.reason for r in parsed.rejected)
    assert reasons == [
        "cannot tell anime from manga",
        "entry is not an object",
        "missing AniList media id",
    ]


def test_anilist_typeless_entry_rejected_without_default() -> None:
    plain = parse_anilist({"entries": [{"status": "PLANNING", "media": {"id": 5}}]})
    assert plain.rejected[0].reason == "cannot tell anime from manga"
    assert plain.warnings  # no score format given


def test_anilist_other_shapes() -> None:
    entry = {"status": "CURRENT", "score": 7, "media": {"id": 3, "type": "ANIME"}}
    for doc in (
        [entry],
        {"entries": [entry]},
        {"lists": [{"entries": [entry]}]},
        {"MediaListCollection": {"lists": [{"entries": [entry]}]}},
        {"data": {"MediaListCollection": {"lists": [{"entries": [entry]}]}}},
    ):
        parsed = parse_anilist(doc)
        assert len(parsed.items) == 1 and parsed.items[0].score == 70
    typed = parse_anilist(
        {
            "type": "MANGA",
            "scoreFormat": "POINT_5",
            "entries": [{"status": "CURRENT", "score": 4, "mediaId": 8}],
        }
    )
    assert typed.items[0].media_type is MediaType.MANGA and typed.items[0].score == 80
    assert not typed.warnings


def test_anilist_bad_documents() -> None:
    with pytest.raises(ImportParseError, match="unrecognised"):
        parse_anilist("nope")
    with pytest.raises(ImportParseError, match="no AniList entries"):
        parse_anilist({"foo": 1})
    with pytest.raises(ImportParseError, match="not valid JSON"):
        parse_anilist_file(b"{broken")


@pytest.mark.parametrize(
    ("raw", "fmt", "expected"),
    [
        (85, "POINT_100", 85),
        (7.5, "POINT_10_DECIMAL", 75),
        (8, "POINT_10", 80),
        (4, "POINT_5", 80),
        (1, "POINT_3", 35),
        (2, "POINT_3", 60),
        (3, "POINT_3", 85),
        (0, "POINT_10", None),
        (None, "POINT_10", None),
        ("abc", "POINT_10", None),
        (7, None, 70),
        (85, None, 85),
        (250, "POINT_100", 100),
    ],
)
def test_anilist_score(raw: Any, fmt: str | None, expected: int | None) -> None:
    assert anilist_score(raw, fmt) == expected


def test_anilist_gzip_and_explicit_score_format() -> None:
    packed = gzip.compress(fixture("anilist_export.json"))
    assert len(parse_anilist_file(packed).items) == 5
    parsed = parse_anilist(
        {"entries": [{"status": "CURRENT", "score": 4, "media": {"id": 1, "type": "ANIME"}}]},
        score_format="POINT_5",
    )
    assert parsed.items[0].score == 80


# --- backup ------------------------------------------------------------------------------------


def backup_doc(**overrides: Any) -> bytes:
    doc: dict[str, Any] = {
        "format": "lumtracker-backup",
        "version": 1,
        "exported_at": "2025-01-01T00:00:00Z",
        "entries": [
            {
                "media": {
                    "media_type": "anime",
                    "title": "Frieren",
                    "external_ids": [
                        {"provider": "anilist", "media_type": "anime", "external_id": "154587"},
                        {"provider": "MAL", "media_type": "anime", "external_id": "52991"},
                        {"provider": "x", "media_type": "manga", "external_id": "ignored"},
                    ],
                },
                "status": "current",
                "score": 90,
                "progress": 2,
                "completed_units": [{"kind": "episode", "number": 1}],
            }
        ],
    }
    doc.update(overrides)
    return json.dumps(doc).encode()


def test_backup_parse() -> None:
    parsed = parse_backup(backup_doc())
    (item,) = parsed.items
    assert parsed.source is ImportSource.BACKUP and item.exact
    assert item.refs == (ExternalRef("anilist", "154587"), ExternalRef("mal", "52991"))
    assert item.score == 90 and item.completed_units is not None
    assert item.completed_units[0].number == 1
    assert len(parse_backup(gzip.compress(backup_doc())).items) == 1


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"[]", "not a LumTracker backup"),
        (json.dumps({"format": "other"}).encode(), "not a LumTracker backup"),
        (backup_doc(version=2), "unsupported backup version"),
        (backup_doc(version="1"), "unsupported backup version"),
        (backup_doc(entries=[{"status": "current"}]), "invalid backup at entries.0.media"),
        (backup_doc(entries="nope"), "invalid backup at entries"),
        (b"{nope", "not valid JSON"),
    ],
)
def test_backup_rejects(payload: bytes, message: str) -> None:
    with pytest.raises(ImportParseError, match=message):
        parse_backup(payload)
