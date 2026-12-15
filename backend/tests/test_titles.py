"""Title language: the pure helper, the preference API, and every endpoint that shows a title."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine as create_sync_engine
from sqlalchemy import inspect, text

from conftest import PASSWORD
from lumtracker.aggregation.service import AggregationService
from lumtracker.config import AggregationSettings
from lumtracker.db import alembic_config, sync_url
from lumtracker.library.service import displayed_title_expr
from lumtracker.models import (
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaFormat,
    MediaRelation,
    MediaTitle,
    MediaType,
    MediaUnit,
    RelationType,
    TitleKind,
    UnitKind,
)
from lumtracker.preferences.service import localized_titles
from lumtracker.providers import (
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderRegistry,
    SearchResult,
)
from lumtracker.providers.dto import TitleDTO, alternate_titles
from lumtracker.search.service import SearchItem
from lumtracker.titles import DEFAULT_TITLE_LANGUAGE, TitleLanguage, display_title, fallback_kinds

K = TitleKind
FRIEREN = "Sousou no Frieren"
FRIEREN_EN = "Frieren: Beyond Journey's End"
FRIEREN_JA = "葬送のフリーレン"


def T(kind: TitleKind, title: str) -> TitleDTO:
    return TitleDTO(kind=kind, title=title)


# --- display_title (pure) -------------------------------------------------------------------

ALL = [T(K.ROMAJI, FRIEREN), T(K.ENGLISH, FRIEREN_EN), T(K.NATIVE, FRIEREN_JA)]


@pytest.mark.parametrize(
    ("preference", "expected"),
    [
        ("english", FRIEREN_EN),
        ("romaji", FRIEREN),
        ("native", FRIEREN_JA),
        ("default", "Stored"),
    ],
)
def test_every_preference_picks_its_kind(preference: str, expected: str) -> None:
    assert display_title(ALL, "Stored", preference) == expected
    assert display_title(ALL, "Stored", TitleLanguage(preference)) == expected


def test_default_is_english() -> None:
    assert DEFAULT_TITLE_LANGUAGE is TitleLanguage.ENGLISH


@pytest.mark.parametrize(
    ("titles", "preference", "expected"),
    [
        ([], "english", "Stored"),
        ([T(K.ROMAJI, "Romaji")], "english", "Romaji"),  # english -> romaji
        ([T(K.NATIVE, "Native")], "english", "Stored"),  # never jumps to native
        ([T(K.ENGLISH, "English")], "romaji", "Stored"),
        ([T(K.ENGLISH, "English")], "native", "Stored"),
        ([T(K.SYNONYM, "Alias")], "english", "Stored"),  # aliases are not translations
        ([T(K.SYNONYM, "Alias")], "romaji", "Stored"),
        ([T(K.ENGLISH, "English")], "default", "Stored"),
    ],
)
def test_fallback_chain(titles: list[TitleDTO], preference: str, expected: str) -> None:
    assert display_title(titles, "Stored", preference) == expected


def test_blank_and_whitespace_titles_are_ignored_and_trimmed() -> None:
    class Row:
        def __init__(self, kind: TitleKind, title: str) -> None:
            self.kind, self.title = kind, title

    rows = [Row(K.ENGLISH, ""), Row(K.ENGLISH, "   "), Row(K.ROMAJI, "  Romaji  ")]
    assert display_title(rows, "Stored", "english") == "Romaji"
    rows.append(Row(K.ENGLISH, "\t English \n"))
    assert display_title(rows, "Stored", "english") == "English"


def test_first_title_of_a_kind_wins_and_duplicates_are_harmless() -> None:
    titles = [T(K.ENGLISH, "First"), T(K.ENGLISH, "Second"), T(K.ENGLISH, "First")]
    assert display_title(titles, "Stored", "english") == "First"
    # The same text under two kinds is fine too.
    assert display_title([T(K.ROMAJI, "Same"), T(K.ENGLISH, "Same")], "Stored", "english") == "Same"


def test_main_title_returned_as_stored() -> None:
    assert display_title([], " Padded ", "english") == " Padded "
    assert display_title([], "Stored", "klingon") == "Stored"  # unknown value = default
    assert fallback_kinds(TitleLanguage.DEFAULT) == ()


def test_alternate_titles_helper_trims_and_skips_blanks() -> None:
    out = alternate_titles(romaji=" Ro ", english="", native=None)
    assert [(t.kind, t.title) for t in out] == [(K.ROMAJI, "Ro")]
    assert alternate_titles() == ()


# --- fixtures -------------------------------------------------------------------------------


def run(c: TestClient, fn: Callable[[Any], Any]) -> Any:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def go() -> Any:
        async with factory() as s:
            out = await fn(s)
            await s.commit()
            return out

    return c.portal.call(go)  # type: ignore[union-attr]


def make_media(
    c: TestClient,
    stored: str,
    *,
    english: str | None = None,
    romaji: str | None = None,
    native: str | None = None,
    media_type: MediaType = MediaType.ANIME,
    track: bool = True,
    units: list[datetime] | None = None,
) -> int:
    """Insert a work; ``track`` adds it to the first user's library."""

    async def fn(s: Any) -> int:
        media = Media(media_type=media_type, format=MediaFormat.TV, title=stored)
        for kind, value in ((K.ENGLISH, english), (K.ROMAJI, romaji), (K.NATIVE, native)):
            if value is not None:
                media.titles.append(MediaTitle(kind=kind, title=value))
        for i, when in enumerate(units or [], start=1):
            media.units.append(MediaUnit(kind=UnitKind.EPISODE, number=float(i), released_at=when))
        s.add(media)
        await s.flush()
        if track:
            s.add(
                LibraryEntry(
                    user_id=1,
                    media_id=media.id,
                    status=LibraryStatus.COMPLETED,
                    score=90,
                    progress=1,
                    completed_on=datetime.now(UTC).date(),
                )
            )
        return int(media.id)

    return int(run(c, fn))


@pytest.fixture
def frieren(auth_client: TestClient) -> int:
    return make_media(auth_client, FRIEREN, english=FRIEREN_EN, romaji=FRIEREN, native=FRIEREN_JA)


def pref(c: TestClient, value: str) -> None:
    r = c.patch("/api/me/preferences", json={"title_language": value})
    assert r.status_code == 200, r.text


def switch_to_bob(c: TestClient) -> None:
    c.post("/api/users", json={"username": "bob", "password": PASSWORD})
    c.post("/api/auth/logout")
    r = c.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
    assert r.status_code == 200


def switch_to_admin(c: TestClient) -> None:
    c.post("/api/auth/logout")
    r = c.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    assert r.status_code == 200


def library_titles(c: TestClient, **params: Any) -> list[str]:
    body = c.get("/api/library", params={"limit": 200, **params}).json()
    return [e["media"]["title"] for e in body["items"]]


# --- preference API ------------------------------------------------------------------------


def test_requires_auth(client: TestClient) -> None:
    assert client.get("/api/me/preferences").status_code == 401
    assert client.patch("/api/me/preferences", json={"title_language": "native"}).status_code == 401


def test_new_users_default_to_english(auth_client: TestClient) -> None:
    assert auth_client.get("/api/me/preferences").json() == {
        "title_language": "english",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }


def test_patch_persists_and_returns_the_value(auth_client: TestClient) -> None:
    r = auth_client.patch("/api/me/preferences", json={"title_language": "native"})
    assert r.json() == {
        "title_language": "native",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }
    assert auth_client.get("/api/me/preferences").json() == {
        "title_language": "native",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }
    pref(auth_client, "default")
    assert auth_client.get("/api/me/preferences").json() == {
        "title_language": "default",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }
    pref(auth_client, "english")
    assert auth_client.get("/api/me/preferences").json() == {
        "title_language": "english",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }


def test_empty_patch_changes_nothing(auth_client: TestClient) -> None:
    pref(auth_client, "romaji")
    assert auth_client.patch("/api/me/preferences", json={}).json() == {
        "title_language": "romaji",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }


@pytest.mark.parametrize("value", ["klingon", "", "ENGLISH ", 3, None])
def test_unknown_value_is_422_and_nothing_changes(auth_client: TestClient, value: Any) -> None:
    pref(auth_client, "native")
    r = auth_client.patch("/api/me/preferences", json={"title_language": value})
    if value is None:
        assert r.status_code == 200  # null = "not sent"
    else:
        assert r.status_code == 422
    assert auth_client.get("/api/me/preferences").json() == {
        "title_language": "native",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }


def test_preferences_are_isolated_between_users(auth_client: TestClient) -> None:
    pref(auth_client, "native")
    switch_to_bob(auth_client)
    assert auth_client.get("/api/me/preferences").json() == {
        "title_language": "english",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }
    pref(auth_client, "romaji")
    switch_to_admin(auth_client)
    assert auth_client.get("/api/me/preferences").json() == {
        "title_language": "native",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }


def test_a_stale_stored_value_falls_back_to_the_default(auth_client: TestClient) -> None:
    from lumtracker.models import UserPreference

    run(auth_client, lambda s: _add(s, UserPreference(user_id=1, key="title_language", value="x")))
    assert auth_client.get("/api/me/preferences").json() == {
        "title_language": "english",
        "watch_region": None,
        "ui_mode": "auto",
        "hidden_modules": [],
    }


async def _add(s: Any, row: Any) -> None:
    s.add(row)


# --- library, media, relink -----------------------------------------------------------------


def test_library_list_and_detail_follow_the_preference(
    auth_client: TestClient, frieren: int
) -> None:
    expected = {
        "english": FRIEREN_EN,
        "romaji": FRIEREN,
        "native": FRIEREN_JA,
        "default": FRIEREN,
    }
    entry_id = auth_client.get("/api/library").json()["items"][0]["id"]
    for language, shown in expected.items():
        pref(auth_client, language)
        item = auth_client.get("/api/library").json()["items"][0]["media"]
        assert item["title"] == shown and item["original_title"] == FRIEREN
        detail = auth_client.get(f"/api/library/{entry_id}").json()["media"]
        assert detail["title"] == shown


def test_stored_romaji_shows_english_by_default_and_falls_back_cleanly(
    auth_client: TestClient, frieren: int
) -> None:
    make_media(auth_client, "Kimi no Na wa.", romaji="Kimi no Na wa.")  # no english at all
    make_media(auth_client, "Cowboy Bebop")  # no alternates at all
    titles = library_titles(auth_client)  # default preference: english
    assert sorted(titles) == sorted([FRIEREN_EN, "Kimi no Na wa.", "Cowboy Bebop"])


def test_media_detail_title_and_all_titles(auth_client: TestClient, frieren: int) -> None:
    body = auth_client.get(f"/api/media/{frieren}").json()
    assert body["title"] == FRIEREN_EN and body["original_title"] == FRIEREN
    assert {(t["kind"], t["title"]) for t in body["titles"]} == {
        ("english", FRIEREN_EN),
        ("romaji", FRIEREN),
        ("native", FRIEREN_JA),
    }
    pref(auth_client, "native")
    assert auth_client.get(f"/api/media/{frieren}").json()["title"] == FRIEREN_JA


def test_other_users_are_unaffected(auth_client: TestClient, frieren: int) -> None:
    pref(auth_client, "native")
    switch_to_bob(auth_client)
    assert auth_client.get(f"/api/media/{frieren}").json()["title"] == FRIEREN_EN
    pref(auth_client, "romaji")
    assert auth_client.get(f"/api/media/{frieren}").json()["title"] == FRIEREN
    switch_to_admin(auth_client)
    assert auth_client.get(f"/api/media/{frieren}").json()["title"] == FRIEREN_JA


def test_related_works_on_the_media_page_are_localized(auth_client: TestClient) -> None:
    a = make_media(auth_client, "A stored", english="A english")
    b = make_media(auth_client, "B stored", english="B english")

    async def fn(s: Any) -> None:
        s.add(MediaRelation(source_id=a, target_id=b, relation_type=RelationType.SEQUEL))

    run(auth_client, fn)
    rel = auth_client.get(f"/api/media/{a}").json()["relations"][0]["media"]
    assert rel["title"] == "B english" and rel["original_title"] == "B stored"


def test_relink_preview_target_is_localized(auth_client: TestClient) -> None:
    src = make_media(auth_client, "Source", english="Source EN")
    dst = make_media(auth_client, "Target stored", english="Target EN", track=False)
    r = auth_client.post(
        f"/api/library/{_entry(auth_client, src)}/relink", json={"media_id": dst, "dry_run": True}
    )
    assert r.status_code == 200, r.text
    assert r.json()["target"]["title"] == "Target EN"
    pref(auth_client, "default")
    r = auth_client.post(
        f"/api/library/{_entry(auth_client, src)}/relink", json={"media_id": dst, "dry_run": True}
    )
    assert r.json()["target"]["title"] == "Target stored"


def _entry(c: TestClient, media_id: int) -> int:
    items = c.get("/api/library", params={"limit": 200}).json()["items"]
    return int(next(e["id"] for e in items if e["media"]["id"] == media_id))


# --- sorting --------------------------------------------------------------------------------


def seed_sortable(c: TestClient) -> None:
    # stored order:  Cowboy Bebop, Kimi no Na wa., Sousou no Frieren
    # english order: Cowboy Bebop, Frieren..., Your Name
    make_media(c, "Cowboy Bebop")
    make_media(c, "Kimi no Na wa.", english="Your Name", romaji="Kimi no Na wa.")
    make_media(c, FRIEREN, english=FRIEREN_EN, romaji=FRIEREN)
    make_media(c, "Whitespace Show", english="   ", romaji="  aardvark romaji ")


def test_sort_by_title_uses_the_displayed_title(auth_client: TestClient) -> None:
    seed_sortable(auth_client)
    assert library_titles(auth_client, sort="title") == [
        "aardvark romaji",  # blank english skipped -> trimmed romaji
        "Cowboy Bebop",
        FRIEREN_EN,
        "Your Name",
    ]
    assert library_titles(auth_client, sort="title", descending="true")[0] == "Your Name"
    pref(auth_client, "default")
    assert library_titles(auth_client, sort="title") == [
        "Cowboy Bebop",
        "Kimi no Na wa.",
        FRIEREN,
        "Whitespace Show",
    ]
    pref(auth_client, "romaji")
    assert library_titles(auth_client, sort="title") == [
        "aardvark romaji",
        "Cowboy Bebop",
        "Kimi no Na wa.",
        FRIEREN,
    ]


def test_title_sort_paginates_exactly(auth_client: TestClient) -> None:
    seed_sortable(auth_client)
    pages = [library_titles(auth_client, sort="title", limit=2, offset=o) for o in (0, 2, 4)]
    assert pages == [["aardvark romaji", "Cowboy Bebop"], [FRIEREN_EN, "Your Name"], []]
    body = auth_client.get("/api/library", params={"sort": "title", "limit": 2}).json()
    assert body["total"] == 4


def test_sql_expression_matches_the_python_helper(auth_client: TestClient) -> None:
    """The SQL used for sorting and ``display_title`` must never disagree."""
    from sqlalchemy import select

    seed_sortable(auth_client)
    make_media(auth_client, "Only native", native="日本語")

    async def fn(s: Any) -> list[tuple[str, str, str, str]]:
        out = []
        medias: list[Media] = list((await s.scalars(select(Media))).unique().all())
        for language in TitleLanguage:
            rows = await s.execute(select(Media.id, displayed_title_expr(language)))
            sql = dict(rows.all())
            for m in medias:
                ordered: list[MediaTitle] = sorted(m.titles, key=lambda t: t.id)
                py = display_title(ordered, m.title, language)
                out.append((language.value, m.title, sql[m.id].strip(), py.strip()))
        return out

    for language, stored, sql, py in run(auth_client, fn):
        assert sql == py, (language, stored)


def test_franchise_grouped_view_sorts_and_titles_by_displayed_title(
    auth_client: TestClient,
) -> None:
    z = make_media(auth_client, "Zeta stored", english="Alpha english")
    m = make_media(auth_client, "Mid")
    s_ = make_media(auth_client, "Alpha stored", english="Zulu english")
    z2 = make_media(auth_client, "Zeta two", english="Alpha two english", track=False)

    async def fn(s: Any) -> None:
        s.add(MediaRelation(source_id=z, target_id=z2, relation_type=RelationType.SEQUEL))

    run(auth_client, fn)
    body = auth_client.get("/api/library/franchises", params={"sort": "title"}).json()
    assert [g["title"] for g in body["items"]] == ["Alpha english", "Mid", "Zulu english"]
    assert [g["entries"][0]["media"]["id"] for g in body["items"]] == [z, m, s_]
    pref(auth_client, "default")
    body = auth_client.get("/api/library/franchises", params={"sort": "title"}).json()
    assert [g["title"] for g in body["items"]] == ["Alpha stored", "Mid", "Zeta stored"]


def test_franchise_endpoint_titles(auth_client: TestClient) -> None:
    a = make_media(auth_client, "One stored", english="One EN")
    b = make_media(auth_client, "Two stored", english="Two EN")

    async def fn(s: Any) -> None:
        s.add(MediaRelation(source_id=a, target_id=b, relation_type=RelationType.SEQUEL))
        s.add(MediaRelation(source_id=b, target_id=a, relation_type=RelationType.PREQUEL))

    run(auth_client, fn)
    body = auth_client.get(f"/api/media/{b}/franchise").json()
    assert body["title"] == "One EN"
    assert [p["media"]["title"] for p in body["parts"]] == ["One EN", "Two EN"]
    pref(auth_client, "default")
    body = auth_client.get(f"/api/media/{b}/franchise").json()
    assert [p["media"]["title"] for p in body["parts"]] == ["One stored", "Two stored"]


# --- calendar, feed, stats ------------------------------------------------------------------


def soon(hours: int = 48) -> datetime:
    return datetime.now(UTC).replace(minute=30, second=0, microsecond=0) + timedelta(hours=hours)


def test_calendar_and_new_feed(auth_client: TestClient) -> None:
    mid = make_media(auth_client, "Stored Cal", english="English Cal", units=[soon()])
    day = soon().date()
    cal = auth_client.get("/api/calendar", params={"start": str(day), "end": str(day)}).json()
    assert cal["items"][0]["media"]["title"] == "English Cal"
    pref(auth_client, "default")
    cal = auth_client.get("/api/calendar", params={"start": str(day), "end": str(day)}).json()
    assert cal["items"][0]["media"]["title"] == "Stored Cal"

    async def announce(s: Any) -> None:
        from sqlalchemy import update

        await s.execute(
            update(MediaUnit)
            .where(MediaUnit.media_id == mid)
            .values(announced_at=datetime.now(UTC), first_seen_at=datetime.now(UTC) + timedelta(1))
        )

    run(auth_client, announce)
    since = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    groups = auth_client.get("/api/feed/new", params={"since": since}).json()["groups"]
    assert groups[0]["media"]["title"] == "Stored Cal"
    pref(auth_client, "english")
    groups = auth_client.get("/api/feed/new", params={"since": since}).json()["groups"]
    assert groups[0]["media"]["title"] == "English Cal"


def _ics(c: TestClient) -> str:
    created = c.post("/api/calendar/feed").json()
    body: str = TestClient(c.app).get(created["path"]).text
    return body.replace("\r\n ", "")


def test_ical_feed_uses_the_feed_owners_language(auth_client: TestClient) -> None:
    make_media(auth_client, "Stored Ical", english="English Ical", units=[soon()])
    assert "SUMMARY:English Ical: Episode 1" in _ics(auth_client)
    assert "Tracked in LumTracker: English Ical" in _ics(auth_client)
    pref(auth_client, "default")
    body = _ics(auth_client)
    assert "SUMMARY:Stored Ical: Episode 1" in body and "English Ical" not in body
    # A different signed-in user does not change someone else's feed.
    switch_to_bob(auth_client)
    pref(auth_client, "native")
    switch_to_admin(auth_client)
    assert "Stored Ical" in _ics(auth_client)


def test_stats_recap_top_rated_title(auth_client: TestClient) -> None:
    make_media(auth_client, "Stored Top", english="English Top")
    year = datetime.now(UTC).year
    body = auth_client.get("/api/stats", params={"year": year}).json()
    assert body["recap"]["highest_rated"]["title"] == "English Top"
    pref(auth_client, "default")
    body = auth_client.get("/api/stats", params={"year": year}).json()
    assert body["recap"]["highest_rated"]["title"] == "Stored Top"


async def test_localized_titles_helper_batches_and_handles_unknown_ids(
    auth_client: TestClient,
) -> None:
    a = make_media(auth_client, "A", english="A EN")
    b = make_media(auth_client, "B")

    async def fn(s: Any) -> dict[int, str]:
        return await localized_titles(s, [a, b, 9999, a], TitleLanguage.ENGLISH)

    assert run(auth_client, fn) == {a: "A EN", b: "B"}


# --- search and discovery --------------------------------------------------------------------


def hit(provider: str, ref: str, title: str, *titles: TitleDTO, **kw: Any) -> SearchResult:
    return SearchResult(
        provider=provider,
        external_id=ref,
        media_type=kw.pop("media_type", MediaType.ANIME),
        title=title,
        titles=titles,
        **kw,
    )


@dataclass
class World:
    hits: dict[str, list[SearchResult]]
    recs: dict[str, list[SearchResult]]


class Fake(MetadataProvider):
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME}), has_recommendations=True
    )

    def __init__(self, options: Mapping[str, Any] | None = None, *, world: World) -> None:
        super().__init__(options)
        self.world = world

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        return self.world.hits.get(self.name, [])[:limit]

    async def recommendations(
        self, external_id: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        return self.world.recs.get(self.name, [])[:limit]

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        raise NotFound(external_id, provider=self.name)


class AniList(Fake):
    name: ClassVar[str] = "anilist"
    display_name: ClassVar[str] = "AniList"


class Jikan(Fake):
    name: ClassVar[str] = "jikan"
    display_name: ClassVar[str] = "Jikan"


@pytest.fixture
def world() -> World:
    return World(
        hits={
            "anilist": [
                hit(
                    "anilist",
                    "1",
                    "Sousou no Frieren",
                    T(K.ROMAJI, "Sousou no Frieren"),
                    T(K.ENGLISH, "Frieren EN"),
                    T(K.NATIVE, FRIEREN_JA),
                ),
                hit("anilist", "2", "Only Romaji", T(K.ROMAJI, "Only Romaji")),
                hit("anilist", "3", "No Alternates"),
            ],
            "jikan": [
                # same work as AniList's first hit, with a different english spelling
                hit("jikan", "10", "Sousou no Frieren", T(K.ENGLISH, "Frieren (Jikan)")),
            ],
        },
        recs={
            "anilist": [hit("anilist", "7", "Rec Romaji", T(K.ENGLISH, "Rec English"))],
        },
    )


@pytest.fixture
def setup(auth_client: TestClient, world: World) -> TestClient:
    app: Any = auth_client.app
    settings = app.state.settings
    settings.aggregation = AggregationSettings(
        provider_timeout=0.5, cache_images=False, discovery_cache_seconds=0
    )
    registry = ProviderRegistry(
        classes={"anilist": AniList, "jikan": Jikan},
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    app.state.providers = registry
    app.state.aggregation = AggregationService(registry, settings.aggregation)
    app.state.discovery_cache = None
    return auth_client


def search_titles(c: TestClient) -> dict[str, str]:
    r = c.get("/api/search", params={"q": "x", "type": "anime"})
    assert r.status_code == 200, r.text
    return {x["original_title"]: x["title"] for x in r.json()["results"]}


def test_search_results_follow_the_preference_before_adding(setup: TestClient) -> None:
    assert search_titles(setup) == {
        "Sousou no Frieren": "Frieren EN",  # highest-priority source's english wins
        "Only Romaji": "Only Romaji",
        "No Alternates": "No Alternates",
    }
    pref(setup, "native")
    shown = search_titles(setup)
    assert shown["Sousou no Frieren"] == FRIEREN_JA and shown["Only Romaji"] == "Only Romaji"
    pref(setup, "default")
    assert search_titles(setup)["Sousou no Frieren"] == "Sousou no Frieren"


def test_search_merges_alternates_from_every_source() -> None:
    primary = hit("anilist", "1", "Main", T(K.ROMAJI, "Main"))
    other = hit("jikan", "2", "Main", T(K.ENGLISH, "English from Jikan"))
    item = SearchItem(MediaType.ANIME, [primary, other])
    assert item.display_title(TitleLanguage.ENGLISH) == "English from Jikan"
    assert item.display_title(TitleLanguage.ROMAJI) == "Main"
    assert item.display_title(TitleLanguage.NATIVE) == "Main"


def test_search_uses_stored_titles_for_known_works(setup: TestClient) -> None:
    mid = make_media(
        setup, "Sousou no Frieren", english="Stored English", romaji="Sousou no Frieren"
    )

    async def fn(s: Any) -> None:
        from lumtracker.models import ExternalId

        s.add(
            ExternalId(
                media_id=mid, media_type=MediaType.ANIME, provider="anilist", external_id="1"
            )
        )

    run(setup, fn)
    shown = search_titles(setup)
    assert shown["Sousou no Frieren"] == "Stored English"  # not the provider's alternate


def test_discovery_titles_and_because(setup: TestClient, world: World) -> None:
    mid = make_media(setup, "Because stored", english="Because English")

    async def fn(s: Any) -> None:
        from lumtracker.models import ExternalId

        s.add(
            ExternalId(
                media_id=mid, media_type=MediaType.ANIME, provider="anilist", external_id="5"
            )
        )

    run(setup, fn)
    r = setup.get("/api/discover", params={"kind": "because", "media_id": mid, "type": "anime"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["because"]["title"] == "Because English"
    assert [x["title"] for x in body["results"]] == ["Rec English"]
    pref(setup, "default")
    body = setup.get(
        "/api/discover", params={"kind": "because", "media_id": mid, "type": "anime"}
    ).json()
    assert body["because"]["title"] == "Because stored"
    assert [x["title"] for x in body["results"]] == ["Rec Romaji"]


# --- automation & notifications ---------------------------------------------------------------


def test_automation_rule_titles(auth_client: TestClient) -> None:
    mid = make_media(auth_client, "Rule stored", english="Rule English")
    r = auth_client.post("/api/automation/rules", json={"media_id": mid})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "Rule English" and r.json()["media_title"] == "Rule English"
    pref(auth_client, "default")
    rule = auth_client.get("/api/automation/rules").json()[0]
    assert rule["media_title"] == "Rule stored"


# --- import preview --------------------------------------------------------------------------


def test_import_preview_media_title_is_localized(auth_client: TestClient) -> None:
    from portability_fakes import World as PWorld
    from portability_fakes import install, seed_media

    install(auth_client, PWorld())
    fixture = Path(__file__).parent / "fixtures" / "portability" / "mal_anime.xml"
    mid = seed_media(auth_client, "Frieren stored", {"mal": "52991"}, unit_count=28, units=28)

    async def fn(s: Any) -> None:
        media = await s.get(Media, mid)
        media.titles.append(MediaTitle(kind=K.ENGLISH, title="Frieren English"))

    run(auth_client, fn)
    auth_client.post("/api/library", json={"media_id": mid, "status": "current", "progress": 5})

    def titles() -> list[str]:
        report = auth_client.post(
            "/api/import/preview",
            data={"source": "mal"},
            files={"file": ("l.xml", fixture.read_bytes())},
        ).json()
        return [m["media_title"] for m in report["matched"] if m["media_id"] == mid] + [
            c["media_title"] for c in report["conflicts"]
        ]

    assert set(titles()) == {"Frieren English"}
    pref(auth_client, "default")
    assert set(titles()) == {"Frieren stored"}


# --- migration -------------------------------------------------------------------------------


async def test_migration_on_populated_database(tmp_path: Path) -> None:
    from alembic import command

    url = f"sqlite+aiosqlite:///{tmp_path / 'm.db'}"
    cfg = alembic_config(url)
    await asyncio.to_thread(command.upgrade, cfg, "0012")
    engine = create_sync_engine(sync_url(url))
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into user (username, password_hash, is_admin, created_at) "
                    "values ('old', 'x', 1, '2026-01-01 00:00:00')"
                )
            )
        assert "user_preference" not in inspect(engine).get_table_names()
        await asyncio.to_thread(command.upgrade, cfg, "head")
        columns = {c["name"] for c in inspect(engine).get_columns("user_preference")}
        assert columns == {"user_id", "key", "value"}
        with engine.begin() as conn:
            assert conn.execute(text("select count(*) from user")).scalar() == 1
            assert conn.execute(text("select count(*) from user_preference")).scalar() == 0
            # Cascade: deleting a user removes their settings.
            conn.execute(text("pragma foreign_keys=on"))
            conn.execute(
                text("insert into user_preference (user_id, key, value) values (1, 'k', 'v')")
            )
            conn.execute(text("delete from user where id = 1"))
            assert conn.execute(text("select count(*) from user_preference")).scalar() == 0
        await asyncio.to_thread(command.downgrade, cfg, "0012")
        assert "user_preference" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_existing_users_get_the_default_after_upgrade(tmp_path: Path) -> None:
    """A database from before the setting: the first start serves ``english`` for everyone."""
    from alembic import command

    from lumtracker.config import Settings
    from lumtracker.main import create_app

    data = tmp_path / "data"
    data.mkdir()
    db = data / "lumtracker.db"
    cfg = alembic_config(f"sqlite+aiosqlite:///{db}")
    command.upgrade(cfg, "0012")
    engine = create_sync_engine(f"sqlite:///{db}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into user (username, password_hash, is_admin, created_at, is_active) "
                "values ('legacy', 'x', 1, '2026-01-01 00:00:00', 1)"
            )
        )
    engine.dispose()
    with TestClient(create_app(Settings())) as c:
        # No password is known for the legacy row: create a session through the DB layer.
        from lumtracker.preferences.service import get_title_language

        assert c.portal is not None
        factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

        async def go() -> TitleLanguage:
            async with factory() as s:
                return await get_title_language(s, 1)

        assert c.portal.call(go) is TitleLanguage.ENGLISH


def test_ui_mode_defaults_to_auto_and_persists(auth_client: TestClient) -> None:
    assert auth_client.get("/api/me/preferences").json()["ui_mode"] == "auto"
    r = auth_client.patch("/api/me/preferences", json={"ui_mode": "mobile"})
    assert r.status_code == 200
    assert r.json()["ui_mode"] == "mobile"
    # Other fields are untouched by it, and it is untouched by them.
    auth_client.patch("/api/me/preferences", json={"title_language": "native"})
    prefs = auth_client.get("/api/me/preferences").json()
    assert (prefs["ui_mode"], prefs["title_language"]) == ("mobile", "native")
    assert (
        auth_client.patch("/api/me/preferences", json={"ui_mode": "desktop"}).json()["ui_mode"]
        == "desktop"
    )


def test_ui_mode_rejects_unknown_values(auth_client: TestClient) -> None:
    r = auth_client.patch("/api/me/preferences", json={"ui_mode": "tablet"})
    assert r.status_code == 422
    assert auth_client.get("/api/me/preferences").json()["ui_mode"] == "auto"


def test_stale_ui_mode_reads_as_auto(auth_client: TestClient) -> None:
    from lumtracker.models import UserPreference

    run(auth_client, lambda s: _add(s, UserPreference(user_id=1, key="ui_mode", value="hologram")))
    assert auth_client.get("/api/me/preferences").json()["ui_mode"] == "auto"
