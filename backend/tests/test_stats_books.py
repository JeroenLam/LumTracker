"""Stats: book figures (finished books, pages, ratings, authors, genres, reading, recap).

The history is hand-computed (see the comments on each figure). Titles are chosen so that the
ties resolve by title: "Emma" and "Tie A" share the longest page count, "Almanac" and
"Persuasion" the shortest.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event

from lumtracker.models import (
    Creator,
    CreatorKind,
    CreditRole,
    Genre,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaCredit,
    MediaType,
)

ENV_OFF = {
    "LUMTRACKER_PROVIDERS__ANILIST__ENABLED": "false",
    "LUMTRACKER_PROVIDERS__JIKAN__ENABLED": "false",
    "LUMTRACKER_PROVIDERS__MANGADEX__ENABLED": "false",
    "LUMTRACKER_PROVIDERS__MANGAUPDATES__ENABLED": "false",
    "LUMTRACKER_PROVIDERS__OPENLIBRARY__ENABLED": "false",
    "LUMTRACKER_PROVIDERS__GOOGLEBOOKS__ENABLED": "false",
}


def run(c: TestClient, fn: Any) -> Any:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def go() -> Any:
        async with factory() as s:
            out = await fn(s)
            await s.commit()
            return out

    return c.portal.call(go)  # type: ignore[union-attr]


def book(
    *,
    title: str,
    pages: int | None,
    status: LibraryStatus,
    progress: int = 0,
    score: int | None = None,
    completed: date | None = None,
    started: date | None = None,
    updated: datetime = datetime(2024, 1, 1, tzinfo=UTC),
    authors: tuple[Creator, ...] = (),
    translators: tuple[Creator, ...] = (),
    genres: tuple[Genre, ...] = (),
) -> tuple[Media, LibraryEntry, list[MediaCredit], tuple[Genre, ...]]:
    media = Media(media_type=MediaType.BOOK, title=title, unit_count=pages)
    entry = LibraryEntry(
        user_id=1,
        status=status,
        progress=progress,
        score=score,
        completed_on=completed,
        started_on=started,
        updated_at=updated,
    )
    entry.media = media
    credits = [
        MediaCredit(media=media, creator=a, role=CreditRole.AUTHOR, is_main=True) for a in authors
    ] + [MediaCredit(media=media, creator=t, role=CreditRole.TRANSLATOR) for t in translators]
    return media, entry, credits, genres


def seed_history(c: TestClient) -> dict[str, int]:
    """Seed the crafted history; returns media ids by title."""

    async def fn(s: Any) -> dict[str, int]:
        herbert = Creator(kind=CreatorKind.PERSON, name="Herbert")
        austen = Creator(kind=CreatorKind.PERSON, name="Austen")
        anon = Creator(kind=CreatorKind.PERSON, name="Anon Writer")
        trans = Creator(kind=CreatorKind.PERSON, name="Trans Lator")
        classic = Genre(name="Classic")
        scifi = Genre(name="Sci-Fi")
        s.add_all([herbert, austen, anon, trans, classic, scifi])
        completed = LibraryStatus.COMPLETED
        rows = [
            # finished, dated (2023 twice, 2024 four times), one undated, one with no page count
            book(
                title="Dune",
                pages=412,
                status=completed,
                progress=412,
                score=90,
                completed=date(2023, 3, 10),
                authors=(herbert,),
                genres=(classic, scifi),
            ),
            book(
                title="Emma",
                pages=474,
                status=completed,
                progress=474,
                score=70,
                completed=date(2023, 3, 20),
                authors=(austen,),
                genres=(classic,),
            ),
            book(
                title="Persuasion",
                pages=250,
                status=completed,
                progress=250,
                completed=date(2024, 6, 1),
                authors=(austen,),
                genres=(classic,),
            ),
            book(
                title="Rocket",
                pages=None,
                status=completed,
                progress=320,
                score=80,
                completed=date(2024, 6, 15),
                authors=(anon,),
                translators=(trans,),
                genres=(scifi,),
            ),
            # ties with "Emma" (longest, 474) and with "Persuasion"/"Almanac" (no, see below)
            book(
                title="Tie A",
                pages=474,
                status=completed,
                progress=474,
                score=60,
                completed=date(2024, 2, 1),
                authors=(herbert,),
                genres=(scifi,),
            ),
            book(
                title="Tie B",
                pages=300,
                status=completed,
                progress=300,
                completed=date(2024, 2, 2),
                authors=(herbert,),
                genres=(scifi,),
            ),
            # finished without a date: counts in the all-time view only
            book(
                title="Almanac",
                pages=250,
                status=completed,
                progress=250,
                score=50,
                authors=(austen,),
                genres=(classic,),
            ),
            # not finished: pages count (all time), scores and completion do not
            book(
                title="Reading now",
                pages=500,
                status=LibraryStatus.CURRENT,
                progress=120,
                score=100,
                started=date(2024, 7, 1),
                updated=datetime(2024, 7, 1, tzinfo=UTC),
                authors=(herbert,),
            ),
            book(
                title="Rereading",
                pages=200,
                status=LibraryStatus.REPEATING,
                progress=150,
                updated=datetime(2024, 8, 1, tzinfo=UTC),
                authors=(austen,),
            ),
            book(
                title="Unknown length",
                pages=None,
                status=LibraryStatus.CURRENT,
                progress=10,
                updated=datetime(2024, 9, 1, tzinfo=UTC),
            ),
            book(
                title="Paused",
                pages=100,
                status=LibraryStatus.PAUSED,
                progress=30,
            ),
            book(title="Planned", pages=200, status=LibraryStatus.PLANNING),
        ]
        ids: dict[str, int] = {}
        for media, entry, credits, genres in rows:
            s.add(media)
            s.add(entry)
            s.add_all(credits)
            media.genres = list(genres)
            await s.flush()
            ids[media.title] = media.id
        # a manga and an anime in the same library must not leak into the book figures
        manga = Media(media_type=MediaType.MANGA, title="Manga X")
        manga_entry = LibraryEntry(
            user_id=1,
            media=manga,
            status=LibraryStatus.COMPLETED,
            progress=40,
            completed_on=date(2024, 3, 1),
        )
        anime = Media(media_type=MediaType.ANIME, title="Anime Y", unit_duration_minutes=24)
        anime_entry = LibraryEntry(
            user_id=1,
            media=anime,
            status=LibraryStatus.CURRENT,
            progress=2,
            score=95,
        )
        s.add_all([manga, manga_entry, anime, anime_entry])
        await s.flush()
        ids["Manga X"] = manga.id
        return ids

    seeded: dict[str, int] = run(c, fn)
    return seeded


def empty_books(rating_distribution: list[dict[str, Any]]) -> dict[str, Any]:
    """The book block of a library without finished or reading books."""
    return {
        "activity": [],
        "rating_distribution": rating_distribution,
        "mean_rating": None,
        "longest": None,
        "shortest": None,
        "average_pages": None,
        "top_authors": [],
        "top_genres": [],
        "reading_count": 0,
        "currently_reading": [],
    }


def get(c: TestClient, **params: Any) -> dict[str, Any]:
    r = c.get("/api/stats", params=params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def test_book_figures_all_time(auth_client: TestClient) -> None:
    ids = seed_history(auth_client)
    b = get(auth_client, type="book")
    # seven finished books (one undated); the Almanac is finished without a date
    assert b["totals"]["books_finished"] == 7
    # pages: finished counters (412+474+250+320+474+300+250) + reading (120+150+10) + paused 30
    assert b["totals"]["pages_read"] == 2790
    assert b["totals"]["entries"] == 12  # the manga and the anime are out of scope
    assert b["totals"]["chapters_read"] == 0 and b["totals"]["minutes_watched"] == 0
    # the finished books by completion year; the undated one is in no period
    assert b["books"]["activity"] == [
        {"period": "2023", "finished": 2, "pages": 886},
        {"period": "2024", "finished": 4, "pages": 1344},
    ]
    books = b["books"]
    # scored finished books only: 90, 70, 80, 60, 50 (the reading book's 100 is ignored)
    assert books["mean_rating"] == 70.0
    assert {c["key"]: c["count"] for c in books["rating_distribution"]} == {
        "1": 0,
        "2": 0,
        "3": 0,
        "4": 0,
        "5": 1,
        "6": 1,
        "7": 1,
        "8": 1,
        "9": 1,
        "10": 0,
    }
    # 412 + 474 + 250 + 474 + 300 + 250 over six books with a known page count
    assert books["average_pages"] == 360.0
    # longest: 474 for Emma and Tie A, the title decides (Emma)
    assert books["longest"] == {"media_id": ids["Emma"], "title": "Emma", "pages": 474}
    # shortest: 250 for Persuasion and Almanac, the title decides (Almanac)
    assert books["shortest"] == {"media_id": ids["Almanac"], "title": "Almanac", "pages": 250}
    # authors of finished books: Austen 3 (Emma, Persuasion, Almanac), Herbert 3 (Dune, Tie A,
    # Tie B), Anon Writer 1; the translator is not an author
    assert books["top_authors"] == [
        {"key": "Austen", "count": 3},
        {"key": "Herbert", "count": 3},
        {"key": "Anon Writer", "count": 1},
    ]
    # genres of finished books: Classic 4, Sci-Fi 4 (Dune, Rocket, Tie A, Tie B)
    assert books["top_genres"] == [
        {"key": "Classic", "count": 4},
        {"key": "Sci-Fi", "count": 4},
    ]
    # reading (current or repeating), most recently updated first, with pages left
    assert books["reading_count"] == 3
    assert books["currently_reading"] == [
        {
            "media_id": ids["Unknown length"],
            "title": "Unknown length",
            "progress": 10,
            "pages": None,
            "pages_left": None,
        },
        {
            "media_id": ids["Rereading"],
            "title": "Rereading",
            "progress": 150,
            "pages": 200,
            "pages_left": 50,
        },
        {
            "media_id": ids["Reading now"],
            "title": "Reading now",
            "progress": 120,
            "pages": 500,
            "pages_left": 380,
        },
    ]
    assert b["recap"] is None


def test_book_figures_for_a_year(auth_client: TestClient) -> None:
    ids = seed_history(auth_client)
    b = get(auth_client, type="book", year=2024)
    assert b["totals"]["books_finished"] == 4  # Persuasion, Rocket, Tie A, Tie B
    assert b["totals"]["pages_read"] == 1344
    books = b["books"]
    months = {a["period"]: (a["finished"], a["pages"]) for a in books["activity"]}
    assert len(books["activity"]) == 12
    assert months["2024-02"] == (2, 774)  # Tie A 474 + Tie B 300
    assert months["2024-06"] == (2, 570)  # Persuasion 250 + Rocket 320
    assert months["2024-01"] == (0, 0)
    # scored finished books of 2024: Rocket 80, Tie A 60
    assert books["mean_rating"] == 70.0
    # finished in 2024 with a page count: Persuasion 250, Tie A 474, Tie B 300
    assert books["longest"] == {"media_id": ids["Tie A"], "title": "Tie A", "pages": 474}
    assert books["shortest"] == {"media_id": ids["Persuasion"], "title": "Persuasion", "pages": 250}
    # books in scope for 2024 are those with 2024 activity: "Reading now" started in 2024,
    # the others have no date in 2024 and drop out of the year view
    assert books["reading_count"] == 1
    assert books["currently_reading"] == [
        {
            "media_id": ids["Reading now"],
            "title": "Reading now",
            "progress": 120,
            "pages": 500,
            "pages_left": 380,
        }
    ]
    assert books["top_authors"] == [
        {"key": "Herbert", "count": 2},
        {"key": "Anon Writer", "count": 1},
        {"key": "Austen", "count": 1},
    ]
    assert books["top_genres"] == [
        {"key": "Sci-Fi", "count": 3},
        {"key": "Classic", "count": 1},
    ]
    recap = b["recap"]
    assert recap["books"] == {
        "finished": 4,
        "top_genre": "Sci-Fi",
        "highest_rated": {"media_id": ids["Rocket"], "title": "Rocket", "score": 80},
        "busiest_month": "2024-02",
    }
    assert recap["completed_titles"] == 4


def test_mixed_library_recap_carries_book_recap(auth_client: TestClient) -> None:
    seed_history(auth_client)
    b = get(auth_client, year=2024)
    # the manga finished in 2024 counts as a title, the book recap stays about books
    assert b["recap"]["completed_titles"] == 5
    assert b["recap"]["books"]["finished"] == 4
    assert b["recap"]["books"]["busiest_month"] == "2024-02"
    # the book figures of the whole library view are the book ones: the manga is not a book
    months = {a["period"]: a for a in b["books"]["activity"]}
    assert months["2024-02"] == {"period": "2024-02", "finished": 2, "pages": 774}


def test_book_figures_follow_the_type_and_module_filters(auth_client: TestClient) -> None:
    seed_history(auth_client)
    anime = get(auth_client, type="anime")
    assert anime["books"] == empty_books(anime["books"]["rating_distribution"])
    assert anime["totals"]["books_finished"] == 0 and anime["totals"]["pages_read"] == 0
    assert sum(c["count"] for c in anime["books"]["rating_distribution"]) == 0
    # the Watch module has no books at all
    watch = get(auth_client, module="watch")
    assert watch["totals"]["books_finished"] == 0 and watch["books"]["reading_count"] == 0
    # the Read module has them, next to manga
    read = get(auth_client, module="read")
    assert read["totals"]["books_finished"] == 7
    assert read["totals"]["chapters_read"] == 40
    assert read["totals"]["minutes_watched"] == 0


def test_empty_book_figures(auth_client: TestClient) -> None:
    body = auth_client.get("/api/stats").json()
    assert body["books"] == empty_books(body["books"]["rating_distribution"])
    assert len(body["books"]["rating_distribution"]) == 10


def test_book_query_count_is_flat(auth_client: TestClient) -> None:
    """The book figures add no statements per book: a few and many books cost the same."""
    seed_history(auth_client)
    engine = auth_client.app.state.engine.sync_engine  # type: ignore[attr-defined]

    def statements() -> int:
        seen: list[str] = []

        def on(*args: Any) -> None:
            seen.append(args[2])

        event.listen(engine, "before_cursor_execute", on)
        try:
            r = auth_client.get("/api/stats", params={"type": "book", "year": 2024})
        finally:
            event.remove(engine, "before_cursor_execute", on)
        assert r.status_code == 200, r.text
        return len(seen)

    few = statements()

    async def fn(s: Any) -> None:
        genre = Genre(name="Bulk")
        author = Creator(kind=CreatorKind.PERSON, name="Bulk Author")
        s.add_all([genre, author])
        for i in range(40):
            media, entry, credits, _ = book(
                title=f"Bulk {i}",
                pages=100 + i,
                status=LibraryStatus.COMPLETED,
                progress=100 + i,
                score=50 + i % 40,
                completed=date(2024, 1 + i % 12, 1),
                authors=(author,),
                genres=(genre,),
            )
            s.add_all([media, entry, *credits])

    run(auth_client, fn)
    many = statements()
    assert many == few
