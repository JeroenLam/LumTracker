"""Re-linking a library entry to a different work ("wrong match" fixer)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import PASSWORD
from lumtracker.models import (
    LibraryEntry,
    Media,
    MediaFormat,
    MediaType,
    MediaUnit,
    UnitKind,
)
from test_search import World, details, hit, setup, world  # noqa: F401  (fixtures)

Seed = Callable[..., int]


@pytest.fixture
def seed(auth_client: TestClient) -> Seed:
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    def make(
        title: str,
        *,
        numbers: tuple[float, ...] = (1, 2, 3),
        season: int = 0,
        unit_count: int | None = None,
        media_type: MediaType = MediaType.ANIME,
        kind: UnitKind = UnitKind.EPISODE,
    ) -> int:
        async def run() -> int:
            async with factory() as s:
                media = Media(
                    media_type=media_type,
                    format=MediaFormat.TV,
                    title=title,
                    unit_count=unit_count if unit_count is not None else len(numbers),
                )
                media.units = [
                    MediaUnit(kind=kind, season_number=season, number=n) for n in numbers
                ]
                s.add(media)
                await s.commit()
                return media.id

        return int(auth_client.portal.call(run))  # type: ignore[union-attr]

    return make


def add(c: TestClient, media_id: int, **body: Any) -> dict[str, Any]:
    r = c.post("/api/library", json={"media_id": media_id, **body})
    assert r.status_code == 201, r.text
    return dict(r.json())


def mark(c: TestClient, entry: dict[str, Any], through: float) -> dict[str, Any]:
    r = c.post(f"/api/library/{entry['id']}/units", json={"through_number": through})
    assert r.status_code == 200, r.text
    return dict(r.json()["entry"])


def relink(c: TestClient, entry_id: int, **body: Any) -> Any:
    return c.post(f"/api/library/{entry_id}/relink", json=body)


def unit_numbers(c: TestClient, media_id: int, ids: list[int]) -> list[float]:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> list[float]:
        async with factory() as s:
            rows = await s.scalars(
                select(MediaUnit.number).where(
                    MediaUnit.id.in_(ids), MediaUnit.media_id == media_id
                )
            )
            return sorted(rows)

    return list(c.portal.call(run))  # type: ignore[union-attr]


def test_relink_keeps_progress_status_score_notes(auth_client: TestClient, seed: Seed) -> None:
    old, new = seed("Wrong"), seed("Right", numbers=(1, 2, 3, 4))
    e = add(auth_client, old, status="current", score=80, notes="hello")
    e = mark(auth_client, e, 2)
    r = relink(auth_client, e["id"], media_id=new)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["merged"] is False and body["requires_merge"] is False
    assert body["units_mapped"] == 2 and body["unmapped_units"] == []
    assert body["entry"]["id"] == e["id"] and body["entry"]["media"]["id"] == new
    out = body["entry"]
    assert (out["status"], out["score"], out["notes"], out["progress"]) == (
        "current",
        80,
        "hello",
        2,
    )
    assert unit_numbers(auth_client, new, out["completed_unit_ids"]) == [1, 2]
    assert auth_client.get(f"/api/library/{e['id']}").json()["media"]["id"] == new
    # The old media is still there.
    assert auth_client.get(f"/api/media/{old}").status_code == 200


def test_relink_reports_unmappable_units(auth_client: TestClient, seed: Seed) -> None:
    old, new = seed("Wrong", numbers=(1, 2, 3, 4)), seed("Right", numbers=(1, 2))
    e = mark(auth_client, add(auth_client, old, status="current"), 4)
    body = relink(auth_client, e["id"], media_id=new).json()
    assert body["units_mapped"] == 2
    assert [(u["season_number"], u["number"]) for u in body["unmapped_units"]] == [(0, 3), (0, 4)]
    assert body["progress_before"] == 4 and body["progress_after"] == 2
    assert body["progress_clamped"] is True
    assert body["entry"]["progress"] == 2


def test_relink_remaps_by_season_and_number(auth_client: TestClient, seed: Seed) -> None:
    old = seed("S2 as S1", numbers=(1, 2), season=0)
    new = seed("Real", numbers=(1, 2), season=1)
    e = mark(auth_client, add(auth_client, old), 2)
    body = relink(auth_client, e["id"], media_id=new).json()
    # Season 0 episodes do not exist on the target (season 1): nothing maps.
    assert body["units_mapped"] == 0 and len(body["unmapped_units"]) == 2
    # ...but the counter survives, so no progress is lost.
    assert body["entry"]["progress"] == 2


def test_counter_only_progress_survives(auth_client: TestClient, seed: Seed) -> None:
    old, new = seed("Wrong"), seed("Right", unit_count=None)
    e = add(auth_client, old, status="current", progress=2)
    body = relink(auth_client, e["id"], media_id=new).json()
    assert body["entry"]["progress"] == 2 and body["unmapped_units"] == []


def test_dry_run_changes_nothing(auth_client: TestClient, seed: Seed) -> None:
    old, new = seed("Wrong"), seed("Right")
    e = mark(auth_client, add(auth_client, old), 2)
    body = relink(auth_client, e["id"], media_id=new, dry_run=True).json()
    assert body["dry_run"] is True and body["entry"] is None and body["units_mapped"] == 2
    assert body["target"]["title"] == "Right"
    assert auth_client.get(f"/api/library/{e['id']}").json()["media"]["id"] == old


def test_existing_target_entry_requires_merge(auth_client: TestClient, seed: Seed) -> None:
    old, new = seed("Wrong"), seed("Right")
    mine = mark(auth_client, add(auth_client, old, status="current", score=70), 1)
    other = add(auth_client, new)
    r = relink(auth_client, mine["id"], media_id=new)
    assert r.status_code == 409
    assert auth_client.get(f"/api/library/{mine['id']}").json()["media"]["id"] == old
    preview = relink(auth_client, mine["id"], media_id=new, dry_run=True).json()
    assert preview["requires_merge"] is True and preview["target_entry_id"] == other["id"]
    assert auth_client.get(f"/api/library/{mine['id']}").status_code == 200


def test_merge_combines_without_losing_data(auth_client: TestClient, seed: Seed) -> None:
    old, new = seed("Wrong"), seed("Right")
    mine = add(
        auth_client,
        old,
        status="current",
        score=70,
        notes="from old",
        started_on="2024-01-01",
        repeat_count=1,
    )
    mine = mark(auth_client, mine, 3)
    theirs = add(auth_client, new, status="planning", notes="from new", started_on="2025-01-01")
    theirs = mark(auth_client, theirs, 1)
    r = relink(auth_client, mine["id"], media_id=new, merge=True)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["merged"] is True and body["target_entry_id"] == theirs["id"]
    e = body["entry"]
    assert e["id"] == theirs["id"]
    assert (e["progress"], e["score"], e["status"], e["repeat_count"]) == (3, 70, "current", 1)
    # target entry was "current" after marking a unit, so its status wins; score filled in.
    assert e["notes"] == "from new\n\nfrom old"
    assert e["started_on"] == date(2024, 1, 1).isoformat()
    assert unit_numbers(auth_client, new, e["completed_unit_ids"]) == [1, 2, 3]
    assert auth_client.get(f"/api/library/{mine['id']}").status_code == 404
    assert auth_client.get("/api/library").json()["total"] == 1


def test_merge_takes_source_status_when_target_planning(
    auth_client: TestClient, seed: Seed
) -> None:
    old, new = seed("Wrong"), seed("Right")
    mine = add(auth_client, old, status="dropped", notes="same", score=10)
    add(auth_client, new, notes="same", score=55)
    e = relink(auth_client, mine["id"], media_id=new, merge=True).json()["entry"]
    assert (e["status"], e["score"], e["notes"]) == ("dropped", 55, "same")


def test_other_users_unaffected(auth_client: TestClient, seed: Seed) -> None:
    old, new = seed("Wrong"), seed("Right")
    mine = mark(auth_client, add(auth_client, old, status="current", score=90), 2)
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as bob:
        bob.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
        theirs = mark(bob, add(bob, old, score=40), 3)
        assert relink(bob, mine["id"], media_id=new).status_code == 404
        assert relink(auth_client, mine["id"], media_id=new).status_code == 200
        after = bob.get(f"/api/library/{theirs['id']}").json()
        assert after["media"]["id"] == old and after["score"] == 40
        assert len(after["completed_unit_ids"]) == 3


@pytest.mark.parametrize(
    ("kwargs", "status"),
    [
        ({"media_id": 99999}, 404),
        ({}, 422),
        ({"media_id": 1, "provider": "anilist"}, 422),
        ({"provider": "anilist"}, 422),
    ],
)
def test_relink_validation(
    auth_client: TestClient, seed: Seed, kwargs: dict[str, Any], status: int
) -> None:
    e = add(auth_client, seed("A"))
    assert relink(auth_client, e["id"], **kwargs).status_code == status


def test_relink_rejects_same_media_and_type_mismatch(auth_client: TestClient, seed: Seed) -> None:
    a = seed("A")
    manga = seed("M", media_type=MediaType.MANGA, kind=UnitKind.CHAPTER)
    e = add(auth_client, a)
    assert relink(auth_client, e["id"], media_id=a).status_code == 400
    assert relink(auth_client, e["id"], media_id=manga).status_code == 400
    assert relink(auth_client, 9999, media_id=manga).status_code == 404


def test_relink_requires_auth(client: TestClient) -> None:
    assert relink(client, 1, media_id=1).status_code == 401


def test_movie_unit_follows_relink(auth_client: TestClient, seed: Seed) -> None:
    old = seed("Old film", numbers=(1,), media_type=MediaType.MOVIE, kind=UnitKind.MOVIE)
    new = seed("New film", numbers=(1,), media_type=MediaType.MOVIE, kind=UnitKind.MOVIE)
    e = add(auth_client, old, status="completed", progress=1)
    out = relink(auth_client, e["id"], media_id=new).json()["entry"]
    assert out["progress"] == 1 and len(out["completed_unit_ids"]) == 1


def test_relink_by_provider_reference(setup: TestClient, seed: Seed) -> None:  # noqa: F811
    old = seed("Wrong", numbers=(1, 2, 3))
    e = mark(setup, add(setup, old, status="current", score=60), 2)
    r = relink(setup, e["id"], provider="anilist", external_id="154587", media_type="anime")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["target"]["title"] == "Frieren" and body["units_mapped"] == 2
    assert body["entry"]["media"]["id"] == body["target"]["id"] and body["entry"]["score"] == 60
    # Dry run against another provider reference leaves the entry alone.
    pre = relink(
        setup, e["id"], provider="anilist", external_id="9", media_type="anime", dry_run=True
    )
    assert pre.status_code == 200 and pre.json()["entry"] is None
    assert setup.get(f"/api/library/{e['id']}").json()["media"]["id"] == body["target"]["id"]


def test_relink_provider_errors_roll_back(setup: TestClient, seed: Seed) -> None:  # noqa: F811
    e = add(setup, seed("Wrong"))
    r = relink(setup, e["id"], provider="anilist", external_id="nope", media_type="anime")
    assert r.status_code == 404
    r = relink(setup, e["id"], provider="mangadex", external_id="x", media_type="anime")
    assert r.status_code == 422
    assert setup.get(f"/api/library/{e['id']}").json()["media"]["title"] == "Wrong"
    factory: Any = setup.app.state.session_factory  # type: ignore[attr-defined]

    async def count() -> int:
        async with factory() as s:
            return len((await s.scalars(select(LibraryEntry))).all())

    assert setup.portal.call(count) == 1  # type: ignore[union-attr]
