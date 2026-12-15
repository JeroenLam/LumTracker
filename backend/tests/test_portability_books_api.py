"""Goodreads and StoryGraph imports through the API: dry run, commit job, policies and errors.

The book providers are the fakes in ``portability_fakes`` (no network); every other provider
is switched off by environment so an unfiltered search can never reach the internet.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lumtracker.portability import limits
from portability_fakes import BookWorld, install_books, wait_for_job

FIXTURES = Path(__file__).parent / "fixtures" / "portability"
GOODREADS = (FIXTURES / "goodreads_library.csv").read_bytes()
STORYGRAPH = (FIXTURES / "storygraph_library.csv").read_bytes()

LEFT_HAND_QUERY = "The Left Hand of Darkness Ursula K. Le Guin"


@pytest.fixture(autouse=True)
def no_external_providers(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("ANILIST", "JIKAN", "MANGADEX", "MANGAUPDATES", "OPENLIBRARY", "GOOGLEBOOKS"):
        monkeypatch.setenv(f"LUMTRACKER_PROVIDERS__{name}__ENABLED", "false")
    yield


@pytest.fixture
def books() -> BookWorld:
    world = BookWorld()
    # Dune: found by ISBN-13 at Open Library.
    world.hit("openlibrary", "9780441658206", "OL893415W", "Dune")
    world.work("openlibrary", "OL893415W", "Dune", authors=("Frank Herbert",), pages=412)
    # The Martian: Open Library does not know the ISBN, Google Books does.
    world.hit("googlebooks", "9780553418026", "gb-martian", "The Martian")
    world.work("googlebooks", "gb-martian", "The Martian", authors=("Andy Weir",), pages=369)
    # The Left Hand of Darkness: no ISBN in the file, found by title and author.
    world.hit("openlibrary", LEFT_HAND_QUERY, "OL1W", "The Left Hand of Darkness")
    world.work(
        "openlibrary",
        "OL1W",
        "The Left Hand of Darkness",
        authors=("Ursula K. Le Guin",),
        pages=304,
    )
    # Project Hail Mary (StoryGraph only): by title and author.
    world.hit("openlibrary", "Project Hail Mary Andy Weir", "OL-PHM", "Project Hail Mary")
    world.work("openlibrary", "OL-PHM", "Project Hail Mary", authors=("Andy Weir",), pages=476)
    # A title that is only known under another author: not a match.
    world.hit("openlibrary", "Hyperion Dan Simmons", "OL-wrong", "Hyperion")
    world.work("openlibrary", "OL-wrong", "Hyperion", authors=("Someone Else",), pages=10)
    return world


@pytest.fixture
def c(auth_client: TestClient, books: BookWorld) -> TestClient:
    install_books(auth_client, books)
    return auth_client


def upload(
    client: TestClient,
    path: str,
    source: str,
    data: bytes,
    name: str = "library.csv",
    **fields: str,
) -> Any:
    return client.post(
        path, data={"source": source, **fields}, files={"file": (name, data, "text/csv")}
    )


def run_import(client: TestClient, source: str, data: bytes, **fields: str) -> dict[str, Any]:
    r = upload(client, "/api/import/commit", source, data, **fields)
    assert r.status_code == 202, r.text
    job = wait_for_job(client, r.json()["id"])
    assert job["state"] == "done", job
    return job


def message(r: Any) -> str:
    return str(r.json()["error"]["message"])


def library(client: TestClient) -> dict[str, dict[str, Any]]:
    body = client.get("/api/library", params={"limit": 200}).json()
    return {e["media"]["title"]: e for e in body["items"]}


# --- dry run ---------------------------------------------------------------------------------


def test_goodreads_preview_lists_matches_unmatched_and_warnings(
    c: TestClient, books: BookWorld
) -> None:
    r = upload(c, "/api/import/preview", "goodreads", GOODREADS)
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["source"] == "goodreads"
    assert report["total"] == 5  # six rows, one duplicate of Dune
    assert report["matched"] == []
    assert sorted(i["title"] for i in report["to_fetch"]) == [
        "Dune (Dune Chronicles #1)",
        "The Left Hand of Darkness",
        "The Martian",
    ]
    by_title = {i["title"]: i for i in report["to_fetch"]}
    assert by_title["The Martian"]["provider"] == "googlebooks"
    assert by_title["Dune (Dune Chronicles #1)"]["provider"] == "openlibrary"
    unmatched = {i["title"]: i["reason"] for i in report["unmatched"]}
    assert set(unmatched) == {"Piranesi", "Hyperion"}
    assert (
        unmatched["Hyperion"]
        == "not found by ISBN or by title and author at Open Library, Google Books"
    )
    assert any("appears twice" in w for w in report["warnings"])
    assert any("invalid ISBN13" in w for w in report["warnings"])
    # The dry run writes nothing.
    assert library(c) == {}
    searched = {q for _, q in books.searches}
    assert "9780441658206" in searched


def test_storygraph_preview_uses_the_same_pipeline(c: TestClient) -> None:
    report = upload(c, "/api/import/preview", "storygraph", STORYGRAPH).json()
    assert report["source"] == "storygraph"
    assert sorted(i["title"] for i in report["to_fetch"]) == [
        "Dune",
        "Project Hail Mary",
        "The Left Hand of Darkness",
        "The Martian",
    ]
    assert sorted(i["title"] for i in report["unmatched"]) == ["Hyperion", "Piranesi"]


def test_a_file_declared_as_the_other_format_is_refused(c: TestClient) -> None:
    r = upload(c, "/api/import/preview", "goodreads", STORYGRAPH)
    assert r.status_code == 422
    assert "this file is a StoryGraph export" in message(r)


def test_an_unknown_csv_is_refused_clearly(c: TestClient) -> None:
    r = upload(c, "/api/import/preview", "goodreads", b"Name,Score\nx,1\n")
    assert r.status_code == 422
    assert "neither" in message(r)


def test_csv_sources_need_a_file(c: TestClient) -> None:
    r = c.post("/api/import/preview", files={"source": (None, "goodreads")})
    assert r.status_code == 422
    assert "A file is required" in message(r)


def test_the_lookup_limit_is_reported(c: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "BOOK_MAX_LOOKUPS", 1)
    report = upload(c, "/api/import/preview", "goodreads", GOODREADS).json()
    reasons = [i["reason"] for i in report["unmatched"]]
    assert any(r.startswith("not searched: more than 1 books") for r in reasons)
    assert any("only the first 1 books" in w for w in report["warnings"])


# --- commit ----------------------------------------------------------------------------------


def test_goodreads_commit_writes_statuses_scores_dates_and_progress(c: TestClient) -> None:
    job = run_import(c, "goodreads", GOODREADS)
    report = job["report"]
    assert report["source"] == "goodreads"
    assert report["created"] == 3
    assert report["unmatched"] == 2
    assert {p["title"] for p in report["problems"]} == {"Piranesi", "Hyperion"}

    rows = library(c)
    dune = rows["Dune"]
    assert dune["status"] == "completed"
    assert dune["score"] == 100
    assert dune["progress"] == 412
    assert dune["completed_on"] == "2024-03-15"
    assert dune["started_on"] is None
    assert dune["notes"].startswith("A desert planet")

    martian = rows["The Martian"]
    assert martian["status"] == "completed"
    assert martian["score"] == 80
    assert martian["progress"] == 369
    assert martian["repeat_count"] == 1
    assert martian["completed_on"] == "2023-11-02"

    reading = rows["The Left Hand of Darkness"]
    assert reading["status"] == "current"
    assert reading["score"] is None
    assert reading["progress"] == 0


def test_storygraph_commit_maps_dropped_paused_and_planned(c: TestClient) -> None:
    run_import(c, "storygraph", STORYGRAPH)
    rows = library(c)
    assert rows["The Martian"]["status"] == "dropped"
    assert rows["The Martian"]["score"] == 50
    assert rows["The Martian"]["started_on"] == "2023-10-10"
    assert rows["The Martian"]["completed_on"] is None
    assert rows["The Left Hand of Darkness"]["status"] == "paused"
    assert rows["The Left Hand of Darkness"]["score"] == 85
    assert rows["Project Hail Mary"]["status"] == "planning"
    assert rows["Dune"]["started_on"] == "2024-02-01"
    assert rows["Dune"]["completed_on"] == "2024-03-15"
    assert rows["Dune"]["score"] == 75


def test_the_unmatched_block_stops_the_commit_when_not_skipping(c: TestClient) -> None:
    r = upload(c, "/api/import/commit", "goodreads", GOODREADS, skip_unmatched="false")
    assert r.status_code == 409


def test_a_second_import_finds_the_books_locally(c: TestClient, books: BookWorld) -> None:
    run_import(c, "goodreads", GOODREADS)
    books.searches.clear()
    report = upload(c, "/api/import/preview", "goodreads", GOODREADS).json()
    assert sorted(i["title"] for i in report["matched"]) == [
        "Dune (Dune Chronicles #1)",
        "The Left Hand of Darkness",
        "The Martian",
    ]
    assert report["to_fetch"] == []
    assert report["conflicts"] == []
    assert report["unchanged"] == 3


# --- conflict policies -----------------------------------------------------------------------


def test_skip_keeps_the_existing_entry(c: TestClient) -> None:
    run_import(c, "goodreads", GOODREADS)
    run_import(c, "storygraph", STORYGRAPH, on_conflict="skip")
    dune = library(c)["Dune"]
    assert dune["score"] == 100
    assert dune["started_on"] is None


def test_merge_fills_blanks_and_keeps_the_values(c: TestClient) -> None:
    run_import(c, "goodreads", GOODREADS)
    run_import(c, "storygraph", STORYGRAPH, on_conflict="merge-newer-progress")
    dune = library(c)["Dune"]
    assert dune["score"] == 100  # present, so kept
    assert dune["started_on"] == "2024-02-01"  # blank, so filled


def test_overwrite_replaces_the_entry(c: TestClient) -> None:
    run_import(c, "goodreads", GOODREADS)
    job = run_import(c, "storygraph", STORYGRAPH, on_conflict="overwrite")
    assert job["report"]["updated"] >= 1
    dune = library(c)["Dune"]
    assert dune["score"] == 75
    assert dune["started_on"] == "2024-02-01"


# --- jobs and limits ------------------------------------------------------------------------


def test_csv_upload_size_follows_the_upload_limit(
    c: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "MAX_UPLOAD_BYTES", 200)
    r = upload(c, "/api/import/commit", "goodreads", GOODREADS)
    assert r.status_code == 413
