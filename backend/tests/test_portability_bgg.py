"""BoardGameGeek import: mapping, preview, commit, idempotency, policies and errors.

No network: a fake client serves the hand-written XML in ``fixtures/bgg`` (through the real
parsers), so the whole path from XML to rows is exercised.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lumtracker.games.bgg import (
    BggClient,
    CollectionItem,
    GameDetails,
    PlaysPage,
    parse_collection,
    parse_plays,
)
from lumtracker.games.router import bgg_client
from lumtracker.portability import bgg_import, limits
from lumtracker.portability.bgg_schemas import BggImportRequest
from lumtracker.providers import NotFound, ProviderError, ProviderUnavailable
from portability_fakes import wait_for_job

FIX = Path(__file__).parent / "fixtures" / "bgg"
PASSWORD = "correct horse battery staple"
BASE = {"username": "jeroenlam"}


def read(name: str) -> str:
    return (FIX / name).read_text()


class FakeBgg:
    """Serves the fixtures like the real client: collection, two plays pages, details."""

    configured = True

    def __init__(self) -> None:
        self.error: Exception | None = None
        self.detail_error: Exception | None = None
        self.collection_calls = 0
        self.plays_pages: list[int] = []
        self.details: list[int] = []

    async def collection(self, username: str) -> list[CollectionItem]:
        self.collection_calls += 1
        if self.error:
            raise self.error
        return parse_collection(read("collection.xml"))

    async def plays(self, username: str, page: int = 1, **_: Any) -> PlaysPage:
        self.plays_pages.append(page)
        if self.error:
            raise self.error
        if page in (1, 2):
            return parse_plays(read(f"plays_page{page}.xml"))
        return PlaysPage(total=150, page=page)

    async def get(self, bgg_id: int) -> GameDetails:
        self.details.append(bgg_id)
        if self.detail_error:
            raise self.detail_error
        return GameDetails(
            bgg_id=bgg_id,
            name=f"Detailed {bgg_id}",
            year=2000,
            image_url=f"https://img/{bgg_id}.jpg",
            min_players=1,
            max_players=5,
            playing_time=60,
            weight=2.5,
            designers=("D",),
            categories=("C",),
        )


@pytest.fixture
def fake(auth_client: TestClient) -> FakeBgg:
    f = FakeBgg()
    auth_client.app.dependency_overrides[bgg_client] = lambda: f  # type: ignore[attr-defined]
    return f


@pytest.fixture
def bob(auth_client: TestClient) -> Iterator[TestClient]:
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as b:
        assert b.post("/api/auth/login", json={"username": "bob", "password": PASSWORD}).is_success
        yield b


def run(c: TestClient, **fields: Any) -> dict[str, Any]:
    r = c.post("/api/import/bgg/commit", json={**BASE, **fields})
    assert r.status_code == 202, r.text
    job = wait_for_job(c, r.json()["id"])
    assert job["state"] == "done", job
    return job


def plays(c: TestClient) -> dict[int, dict[str, Any]]:
    """Plays by BGG play id, recovered from their dates (each fixture play has its own day)."""
    items = c.get("/api/games/plays", params={"limit": 200}).json()["items"]
    return {int(p["played_at"][8:10]) + 100 * int(p["played_at"][5:7]): p for p in items}


def results(play: dict[str, Any]) -> dict[str, tuple[float | None, bool]]:
    return {r["player_name"]: (r["score"], r["is_winner"]) for r in play["results"]}


# 2024-03-02 (play 1001), 03-09 (1002), 04-01 (1004), 04-05 (1006)
P1001, P1002, P1004, P1006 = 302, 309, 401, 405


# --- auth and configuration ----------------------------------------------------------------


def test_requires_auth(client: TestClient) -> None:
    assert client.get("/api/import/bgg/status").status_code == 401
    assert client.post("/api/import/bgg/preview", json=BASE).status_code == 401
    assert client.post("/api/import/bgg/commit", json=BASE).status_code == 401


def test_not_configured_is_a_clear_503(auth_client: TestClient) -> None:
    auth_client.app.dependency_overrides[bgg_client] = lambda: BggClient("")  # type: ignore[attr-defined]
    status = auth_client.get("/api/import/bgg/status").json()
    assert status["configured"] is False and "docs/providers/bgg.md" in status["message"]
    for path in ("preview", "commit"):
        r = auth_client.post(f"/api/import/bgg/{path}", json=BASE)
        assert r.status_code == 503, r.text
        assert "token" in r.json()["error"]["message"]


def test_status_configured(auth_client: TestClient, fake: FakeBgg) -> None:
    assert auth_client.get("/api/import/bgg/status").json() == {"configured": True, "message": None}


def test_validation(auth_client: TestClient, fake: FakeBgg) -> None:
    both_off = {**BASE, "import_collection": False, "import_plays": False}
    assert auth_client.post("/api/import/bgg/preview", json=both_off).status_code == 422
    assert auth_client.post("/api/import/bgg/preview", json={"username": "a/b"}).status_code == 422
    assert auth_client.post("/api/import/bgg/preview", json={"username": ""}).status_code == 422
    r = auth_client.post("/api/import/preview", files={"source": (None, "bgg")})
    assert r.status_code == 422 and "/api/import/bgg" in r.json()["error"]["message"]


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (NotFound("x", provider="bgg"), 404),
        (ProviderUnavailable("still preparing", provider="bgg"), 502),
        (ProviderError("boom", provider="bgg"), 502),
    ],
)
def test_preview_maps_errors(
    auth_client: TestClient, fake: FakeBgg, error: ProviderError, status: int
) -> None:
    fake.error = error
    assert auth_client.post("/api/import/bgg/preview", json=BASE).status_code == status


def test_commit_reports_provider_failure_in_the_job(auth_client: TestClient, fake: FakeBgg) -> None:
    fake.error = ProviderUnavailable("BoardGameGeek is still preparing; try again later")
    r = auth_client.post("/api/import/bgg/commit", json=BASE)
    job = wait_for_job(auth_client, r.json()["id"])
    assert job["state"] == "failed" and "try again later" in job["error"]


# --- preview -------------------------------------------------------------------------------


def test_preview_counts_and_does_not_write(auth_client: TestClient, fake: FakeBgg) -> None:
    r = auth_client.post("/api/import/bgg/preview", json=BASE)
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["collection_items"], p["plays_found"], p["truncated"]) == (3, 5, False)
    assert (p["games_to_create"], p["games_existing"]) == (3, 0)
    assert (p["plays_to_create"], p["plays_existing"]) == (4, 0)
    assert p["players_to_create"] == ["Anna", "bob"]
    assert p["me_matches"] == ["jeroenlam"] and p["unknown_me_names"] == []
    assert p["rejected"] == [{"play_id": 1003, "reason": "no valid date"}]
    assert any("not board games" in w for w in p["warnings"])
    assert any("appears twice" in w for w in p["warnings"])
    assert any("without a name" in w for w in p["warnings"])
    assert auth_client.get("/api/games").json()["total"] == 0
    assert [p["name"] for p in auth_client.get("/api/games/players").json()["items"]] == ["admin"]
    assert fake.plays_pages == [1, 2]


def test_preview_unknown_me_name_and_mapping(auth_client: TestClient, fake: FakeBgg) -> None:
    p = auth_client.post(
        "/api/import/bgg/preview", json={**BASE, "me_names": ["Jeroen", "ghost"]}
    ).json()
    assert p["me_matches"] == ["jeroen"] and p["unknown_me_names"] == ["ghost"]
    # "jeroenlam" is no longer me, so it appears as an ordinary player with its BGG name.
    assert "Jeroen" not in p["players_to_create"] and "bob" in p["players_to_create"]


def test_preview_collection_only_and_plays_only(auth_client: TestClient, fake: FakeBgg) -> None:
    only_c = auth_client.post(
        "/api/import/bgg/preview", json={**BASE, "import_plays": False}
    ).json()
    assert (only_c["games_to_create"], only_c["plays_to_create"], only_c["plays_found"]) == (
        3,
        0,
        0,
    )
    assert fake.plays_pages == []
    only_p = auth_client.post(
        "/api/import/bgg/preview", json={**BASE, "import_collection": False}
    ).json()
    assert (only_p["collection_items"], only_p["games_to_create"], only_p["plays_to_create"]) == (
        0,
        2,  # only the games that appear in plays: CATAN and Azul
        4,
    )
    assert fake.collection_calls == 1


# --- commit --------------------------------------------------------------------------------


def test_commit_creates_games_players_and_plays(auth_client: TestClient, fake: FakeBgg) -> None:
    job = run(auth_client)
    report = job["report"]
    assert report["source"] == "bgg" and report["failed"] == 1  # the play without a date
    assert report["created"] == 3 + 4 and report["skipped"] == 0
    assert report["bgg"] == {
        "username": "jeroenlam",
        "games_created": 3,
        "games_updated": 0,
        "games_skipped": 0,
        "players_created": 2,
        "plays_created": 4,
        "plays_updated": 0,
        "plays_skipped": 0,
        "plays_failed": 1,
        "truncated": False,
    }
    assert [p["outcome"] for p in report["problems"]] == ["failed"]
    assert job["counters"]["processed"] == job["counters"]["total"] == 8

    games = {g["name"]: g for g in auth_client.get("/api/games").json()["items"]}
    assert set(games) == {"CATAN", "Azul", "Pandemic"}
    catan = games["CATAN"]
    assert (catan["bgg_id"], catan["source"], catan["year"], catan["min_players"]) == (
        13,
        "bgg",
        1995,
        3,
    )
    assert catan["image_url"] == "https://cf.geekdo-images.com/catan.jpg"
    assert games["Azul"]["image_url"] == "https://cf.geekdo-images.com/azul_t.jpg"
    assert games["Pandemic"]["year"] is None and games["Pandemic"]["playing_time_minutes"] is None

    players = {p["name"]: p for p in auth_client.get("/api/games/players").json()["items"]}
    assert set(players) == {"admin", "Anna", "bob"} and players["admin"]["is_me"]

    by = plays(auth_client)
    assert set(by) == {P1001, P1002, P1004, P1006}
    one = by[P1001]
    assert (one["duration_minutes"], one["location"], one["game_name"]) == (90, "Home", "CATAN")
    assert one["notes"] == "Great game, close finish."
    assert results(one) == {"admin": (10.0, True), "Anna": (7.0, False), "bob": (5.0, False)}
    # nowinstats: nobody wins, zero scores are not real scores, quantity goes to the notes.
    two = by[P1002]
    assert results(two) == {"admin": (None, False), "Anna": (None, False)}
    assert two["winners"] == [] and two["duration_minutes"] is None and two["location"] is None
    assert "quantity 3" in two["notes"] and "Three quick games." in two["notes"]
    # No players: only me; incomplete: no winner and a note.
    four = by[P1004]
    assert results(four) == {"admin": (None, False)}
    assert (four["location"], "incomplete" in four["notes"]) == ("Club", True)
    # No win flags: the score rule of docs/games.md applies; "A+" is no number, duplicates merge.
    six = by[P1006]
    assert results(six) == {"admin": (None, False), "Anna": (12.5, True)}


def test_reimport_is_idempotent(auth_client: TestClient, fake: FakeBgg) -> None:
    run(auth_client)
    second = run(auth_client)["report"]
    assert (second["created"], second["updated"]) == (0, 0)
    assert second["skipped"] == 3 + 4 and second["bgg"]["players_created"] == 0
    assert auth_client.get("/api/games").json()["total"] == 3
    assert auth_client.get("/api/games/plays").json()["total"] == 4
    assert len(auth_client.get("/api/games/players").json()["items"]) == 3
    # Preview now reports everything as existing.
    p = auth_client.post("/api/import/bgg/preview", json=BASE).json()
    assert (p["plays_to_create"], p["plays_existing"], p["games_to_create"]) == (0, 4, 0)
    assert p["players_to_create"] == []


def test_identical_plays_are_counted_not_collapsed() -> None:
    play = parse_plays(read("plays_page1.xml")).plays[0]
    data = bgg_import.BggData(
        username="jeroenlam", plays=[play, play.model_copy(update={"play_id": 9})]
    )
    prepared = bgg_import.prepare(data, BggImportRequest(username="jeroenlam"))
    assert len(prepared.plays) == 2  # two plays with the same key stay two plays


def test_existing_players_and_games_are_reused(auth_client: TestClient, fake: FakeBgg) -> None:
    anna = auth_client.post("/api/games/players", json={"name": "ANNA"}).json()
    added = auth_client.post("/api/games/from-bgg", json={"bgg_id": 13}).json()
    assert added["name"] == "Detailed 13"
    job = run(auth_client)
    assert job["report"]["bgg"]["players_created"] == 1  # only bob
    assert job["report"]["bgg"]["games_created"] == 2 and job["report"]["bgg"]["games_skipped"] == 1
    names = {p["name"] for p in auth_client.get("/api/games/players").json()["items"]}
    assert names == {"admin", "ANNA", "bob"}
    assert results(plays(auth_client)[P1001])["ANNA"] == (7.0, False)
    assert anna["id"] in {r["player_id"] for r in plays(auth_client)[P1001]["results"]}
    names = {g["name"] for g in auth_client.get("/api/games").json()["items"]}
    assert names == {"Detailed 13", "Azul", "Pandemic"}  # the existing game is left alone


def test_me_names_map_other_names_to_me(auth_client: TestClient, fake: FakeBgg) -> None:
    run(auth_client, me_names=["Anna"])
    players = {p["name"] for p in auth_client.get("/api/games/players").json()["items"]}
    assert players == {"admin", "Jeroen", "bob"}
    assert results(plays(auth_client)[P1001]) == {
        "Jeroen": (10.0, True),
        "admin": (7.0, False),
        "bob": (5.0, False),
    }


def test_game_policies(auth_client: TestClient, fake: FakeBgg) -> None:
    run(auth_client)
    catan = auth_client.get("/api/games", params={"q": "catan"}).json()["items"][0]
    auth_client.patch(
        f"/api/games/{catan['id']}", json={"name": "My Catan", "year": None, "image_url": None}
    )
    skip = run(auth_client)["report"]["bgg"]
    assert skip["games_skipped"] == 3 and skip["games_updated"] == 0
    merge = run(auth_client, on_conflict="merge")["report"]["bgg"]
    assert merge["games_updated"] == 1  # only the cleared fields of CATAN are filled in
    got = auth_client.get(f"/api/games/{catan['id']}").json()
    assert (got["name"], got["year"]) == ("My Catan", 1995)
    over = run(auth_client, on_conflict="overwrite")["report"]["bgg"]
    assert over["games_updated"] == 1
    assert auth_client.get(f"/api/games/{catan['id']}").json()["name"] == "CATAN"


def test_play_policies(auth_client: TestClient, fake: FakeBgg) -> None:
    run(auth_client)
    play = plays(auth_client)[P1001]
    patch = {"duration_minutes": None, "notes": "my own notes"}
    assert auth_client.patch(f"/api/games/plays/{play['id']}", json=patch).status_code == 200

    skipped = run(auth_client)["report"]["bgg"]
    assert skipped["plays_skipped"] == 4 and skipped["plays_updated"] == 0

    merged = run(auth_client, on_conflict="merge")["report"]["bgg"]
    assert merged["plays_updated"] == 1 and merged["plays_created"] == 0
    got = auth_client.get(f"/api/games/plays/{play['id']}").json()
    assert (got["duration_minutes"], got["notes"]) == (90, "my own notes")

    over = run(auth_client, on_conflict="overwrite")["report"]["bgg"]
    assert over["plays_updated"] == 1
    got = auth_client.get(f"/api/games/plays/{play['id']}").json()
    assert got["notes"] == "Great game, close finish."
    assert auth_client.get("/api/games/plays").json()["total"] == 4


def test_fetch_details_for_new_games(auth_client: TestClient, fake: FakeBgg) -> None:
    run(auth_client, fetch_details=True)
    assert sorted(fake.details) == [13, 30549, 230802]
    games = {g["bgg_id"]: g for g in auth_client.get("/api/games").json()["items"]}
    assert games[13]["name"] == "Detailed 13" and games[13]["weight"] == 2.5
    assert games[13]["designers"] == ["D"]
    # Without the toggle nothing is fetched.
    fake.details.clear()
    run(auth_client)
    assert fake.details == []


def test_detail_failure_is_only_a_warning(auth_client: TestClient, fake: FakeBgg) -> None:
    fake.detail_error = ProviderUnavailable("down")
    report = run(auth_client, fetch_details=True)["report"]
    assert report["bgg"]["games_created"] == 3
    assert any("could not be fetched" in w for w in report["warnings"])
    assert {g["name"] for g in auth_client.get("/api/games").json()["items"]} == {
        "CATAN",
        "Azul",
        "Pandemic",
    }


def test_play_page_limit(
    auth_client: TestClient, fake: FakeBgg, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "BGG_MAX_PLAY_PAGES", 1)
    p = auth_client.post("/api/import/bgg/preview", json=BASE).json()
    assert p["truncated"] is True and p["plays_found"] == 2
    assert any("only the first 2 were read" in w for w in p["warnings"])
    assert fake.plays_pages == [1]
    job = run(auth_client)
    assert job["report"]["bgg"]["truncated"] is True


def test_play_count_limit(
    auth_client: TestClient, fake: FakeBgg, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "BGG_MAX_PLAYS", 1)
    p = auth_client.post("/api/import/bgg/preview", json=BASE).json()
    assert p["truncated"] is True and p["plays_found"] == 1


def test_one_import_at_a_time(auth_client: TestClient, fake: FakeBgg) -> None:
    first = auth_client.post("/api/import/bgg/commit", json=BASE)
    assert first.status_code == 202
    second = auth_client.post("/api/import/bgg/commit", json=BASE)
    assert second.status_code in (202, 409)
    wait_for_job(auth_client, first.json()["id"])


def test_jobs_and_data_are_private(auth_client: TestClient, bob: TestClient, fake: FakeBgg) -> None:
    job = run(auth_client)
    assert bob.get(f"/api/import/jobs/{job['id']}").status_code == 404
    assert bob.get("/api/games").json()["total"] == 0
    assert bob.get("/api/games/plays").json()["total"] == 0
    # Bob imports the same BGG data independently.
    run(bob)
    assert bob.get("/api/games/plays").json()["total"] == 4
    assert auth_client.get("/api/games/plays").json()["total"] == 4


# --- mapping -------------------------------------------------------------------------------


def test_prepare_maps_winners_scores_and_notes() -> None:
    page = parse_plays(read("plays_page1.xml")).plays + parse_plays(read("plays_page2.xml")).plays
    data = bgg_import.BggData(username="jeroenlam", plays=list(page))
    prepared = bgg_import.prepare(data, BggImportRequest(username="JeroenLam"))  # case-insensitive
    by = {p.play_id: p for p in prepared.plays}
    assert set(by) == {1001, 1002, 1004, 1006} and [r.play_id for r in prepared.rejected] == [1003]
    assert by[1001].played_at.date() == date(2024, 3, 2) and by[1001].played_at.hour == 12
    assert [(ln.key, ln.score, ln.is_winner) for ln in by[1001].lines] == [
        (bgg_import.ME, 10.0, True),
        ("anna", 7.0, False),
        ("bob", 5.0, False),
    ]
    assert [ln.is_winner for ln in by[1002].lines] == [False, False]  # nowinstats
    assert [ln.is_winner for ln in by[1006].lines] == [None, None]  # left to the score rule
    assert prepared.players == {"anna": "Anna", "bob": "bob"}


def test_prepare_keeps_a_real_zero_score() -> None:
    xml = (
        '<plays total="1"><play id="1" date="2024-01-01" quantity="1" length="0">'
        '<item name="G" objecttype="thing" objectid="5"/><players>'
        '<player name="A" score="0" win="0"/><player name="B" score="4" win="1"/>'
        "</players></play></plays>"
    )
    data = bgg_import.BggData(username="x", plays=list(parse_plays(xml).plays))
    prepared = bgg_import.prepare(data, BggImportRequest(username="x"))
    assert [ln.score for ln in prepared.plays[0].lines] == [0.0, 4.0]
