"""Per-season scores: API, validation, cascade, isolation, backup round trip, migration."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from conftest import PASSWORD
from lumtracker.db import alembic_config, run_migrations
from lumtracker.models import (
    LibraryEntry,
    LibrarySeasonScore,
    Media,
    MediaFormat,
    MediaType,
    MediaUnit,
    UnitKind,
    UnitProgress,
)
from portability_fakes import seed_media


def seed_series(client: TestClient, seasons: tuple[int, ...] = (0, 1, 2), per: int = 3) -> int:
    """A TMDB-style series: ``per`` episodes in each of ``seasons`` (0 = specials)."""
    factory: Any = client.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> int:
        async with factory() as s:
            media = Media(
                media_type=MediaType.SERIES,
                format=MediaFormat.TV,
                title="Dark",
                unit_count=per * len([x for x in seasons if x]),
            )
            media.units = [
                MediaUnit(kind=UnitKind.EPISODE, season_number=sn, number=float(n))
                for sn in seasons
                for n in range(1, per + 1)
            ]
            s.add(media)
            await s.commit()
            return media.id

    return int(client.portal.call(run))  # type: ignore[union-attr]


def add(c: TestClient, media_id: int, **body: Any) -> dict[str, Any]:
    r = c.post("/api/library", json={"media_id": media_id, **body})
    assert r.status_code == 201, r.text
    return dict(r.json())


def put(c: TestClient, entry_id: int, season: int, score: int) -> Any:
    return c.put(f"/api/library/{entry_id}/seasons/{season}/score", json={"score": score})


def count_scores(c: TestClient) -> int:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> int:
        async with factory() as s:
            return int(await s.scalar(select(func.count()).select_from(LibrarySeasonScore)) or 0)

    return int(c.portal.call(run))  # type: ignore[union-attr]


# --- API -------------------------------------------------------------------------------


def test_entry_starts_without_season_scores(auth_client: TestClient) -> None:
    e = add(auth_client, seed_series(auth_client))
    assert e["season_scores"] == []
    assert auth_client.get(f"/api/library/{e['id']}").json()["season_scores"] == []


def test_set_replace_and_clear_a_season_score(auth_client: TestClient) -> None:
    e = add(auth_client, seed_series(auth_client), score=70)
    r = put(auth_client, e["id"], 2, 85)
    assert r.status_code == 200, r.text
    assert r.json()["season_scores"] == [{"season_number": 2, "score": 85}]
    assert r.json()["score"] == 70  # the overall score is independent
    put(auth_client, e["id"], 1, 40)
    r = put(auth_client, e["id"], 2, 0)  # 0 is a valid score, replaces
    assert r.json()["season_scores"] == [
        {"season_number": 1, "score": 40},
        {"season_number": 2, "score": 0},
    ]
    assert count_scores(auth_client) == 2
    assert auth_client.delete(f"/api/library/{e['id']}/seasons/2/score").status_code == 204
    assert auth_client.delete(f"/api/library/{e['id']}/seasons/2/score").status_code == 204
    got = auth_client.get(f"/api/library/{e['id']}").json()
    assert got["season_scores"] == [{"season_number": 1, "score": 40}] and got["score"] == 70


def test_specials_can_be_scored_and_overall_score_edits_leave_seasons_alone(
    auth_client: TestClient,
) -> None:
    e = add(auth_client, seed_series(auth_client))
    assert put(auth_client, e["id"], 0, 55).status_code == 200
    r = auth_client.patch(f"/api/library/{e['id']}", json={"score": 90})
    assert r.json()["score"] == 90 and r.json()["season_scores"] == [
        {"season_number": 0, "score": 55}
    ]


@pytest.mark.parametrize("score", [101, -1])
def test_season_score_is_validated(auth_client: TestClient, score: int) -> None:
    e = add(auth_client, seed_series(auth_client))
    assert put(auth_client, e["id"], 1, score).status_code == 422
    assert auth_client.put(f"/api/library/{e['id']}/seasons/1/score", json={}).status_code == 422
    assert put(auth_client, e["id"], -1, 50).status_code == 422
    assert count_scores(auth_client) == 0


def test_unknown_season_and_entry_are_404(auth_client: TestClient) -> None:
    e = add(auth_client, seed_series(auth_client))
    assert put(auth_client, e["id"], 7, 50).status_code == 404
    assert put(auth_client, 9999, 1, 50).status_code == 404
    assert auth_client.delete("/api/library/9999/seasons/1/score").status_code == 404


def test_deleting_the_entry_cascades(auth_client: TestClient) -> None:
    e = add(auth_client, seed_series(auth_client))
    put(auth_client, e["id"], 1, 80)
    put(auth_client, e["id"], 2, 60)
    assert count_scores(auth_client) == 2
    assert auth_client.delete(f"/api/library/{e['id']}").status_code == 204
    assert count_scores(auth_client) == 0


def test_database_enforces_range_and_uniqueness(auth_client: TestClient) -> None:
    e = add(auth_client, seed_series(auth_client))
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    async def insert(season: int, score: int) -> None:
        async with factory() as s:
            s.add(LibrarySeasonScore(entry_id=e["id"], season_number=season, score=score))
            await s.commit()

    auth_client.portal.call(insert, 1, 50)  # type: ignore[union-attr]
    with pytest.raises(IntegrityError):
        auth_client.portal.call(insert, 1, 60)  # type: ignore[union-attr]
    with pytest.raises(IntegrityError):
        auth_client.portal.call(insert, 2, 101)  # type: ignore[union-attr]


def test_users_are_isolated(auth_client: TestClient) -> None:
    mid = seed_series(auth_client)
    mine = add(auth_client, mid)
    put(auth_client, mine["id"], 1, 90)
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as bob:
        bob.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
        assert put(bob, mine["id"], 1, 1).status_code == 404
        assert bob.delete(f"/api/library/{mine['id']}/seasons/1/score").status_code == 404
        theirs = add(bob, mid)
        assert theirs["season_scores"] == []
    assert auth_client.get(f"/api/library/{mine['id']}").json()["season_scores"] == [
        {"season_number": 1, "score": 90}
    ]


# --- backup ----------------------------------------------------------------------------


def wipe(c: TestClient) -> None:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> None:
        async with factory() as s:
            await s.execute(delete(UnitProgress))
            await s.execute(delete(LibraryEntry))
            await s.commit()

    c.portal.call(run)  # type: ignore[union-attr]


def restore(c: TestClient, doc: dict[str, Any], **fields: str) -> dict[str, Any]:
    r = c.post(
        "/api/import/backup",
        data={"source": "backup", **fields},
        files={"file": ("b.json", json.dumps(doc).encode())},
    )
    assert r.status_code == 200, r.text
    return dict(r.json())


def series_with_ref(c: TestClient) -> int:
    mid = seed_media(c, "Dark", {"tmdb": "70523"}, media_type=MediaType.SERIES, units=0)
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> None:
        async with factory() as s:
            media = await s.get(Media, mid)
            assert media is not None
            s.add_all(
                MediaUnit(media_id=mid, kind=UnitKind.EPISODE, season_number=sn, number=1.0)
                for sn in (1, 2)
            )
            await s.commit()

    c.portal.call(run)  # type: ignore[union-attr]
    return mid


def test_backup_round_trip_includes_season_scores(auth_client: TestClient) -> None:
    mid = series_with_ref(auth_client)
    e = add(auth_client, mid, score=88)
    put(auth_client, e["id"], 1, 70)
    put(auth_client, e["id"], 2, 95)
    before = auth_client.get("/api/export").json()
    assert before["entries"][0]["season_scores"] == [
        {"season_number": 1, "score": 70},
        {"season_number": 2, "score": 95},
    ]
    wipe(auth_client)
    assert count_scores(auth_client) == 0
    assert restore(auth_client, before)["created"] == 1
    assert auth_client.get("/api/export").json()["entries"] == before["entries"]
    # Restoring on top of itself changes nothing.
    again = restore(auth_client, before, on_conflict="overwrite")
    assert again["updated"] == 0 and again["skipped"] == 1


def test_backup_overwrite_replaces_and_merge_fills_in(auth_client: TestClient) -> None:
    mid = series_with_ref(auth_client)
    e = add(auth_client, mid)
    put(auth_client, e["id"], 1, 70)
    doc = auth_client.get("/api/export").json()
    put(auth_client, e["id"], 1, 10)
    put(auth_client, e["id"], 2, 20)
    # Merge keeps what the user has and adds nothing already scored.
    restore(auth_client, doc, on_conflict="merge-newer-progress")
    scores = auth_client.get(f"/api/library/{e['id']}").json()["season_scores"]
    assert scores == [{"season_number": 1, "score": 10}, {"season_number": 2, "score": 20}]
    # Overwrite restores the backup exactly (season 2 disappears).
    assert restore(auth_client, doc, on_conflict="overwrite")["updated"] == 1
    scores = auth_client.get(f"/api/library/{e['id']}").json()["season_scores"]
    assert scores == [{"season_number": 1, "score": 70}]


def test_old_backups_without_season_scores_still_import(auth_client: TestClient) -> None:
    mid = series_with_ref(auth_client)
    e = add(auth_client, mid)
    put(auth_client, e["id"], 1, 70)
    doc = auth_client.get("/api/export").json()
    for entry in doc["entries"]:
        del entry["season_scores"]
    wipe(auth_client)
    assert restore(auth_client, doc)["created"] == 1
    assert auth_client.get("/api/library").json()["total"] == 1
    assert count_scores(auth_client) == 0


def test_backup_rejects_a_bad_season_score(auth_client: TestClient) -> None:
    mid = series_with_ref(auth_client)
    add(auth_client, mid)
    doc = auth_client.get("/api/export").json()
    doc["entries"][0]["season_scores"] = [{"season_number": 1, "score": 101}]
    r = auth_client.post(
        "/api/import/backup",
        data={"source": "backup"},
        files={"file": ("b.json", json.dumps(doc).encode())},
    )
    assert r.status_code == 422


# --- migration -------------------------------------------------------------------------


def test_migration_0014_upgrades_a_populated_database(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0013")
    with closing(sqlite3.connect(db)) as con:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        assert "library_season_score" not in tables
        con.execute(
            "insert into user (username, is_admin, is_active, created_at) values ('a',1,1,'2026-01-01')"
        )
        con.execute(
            "insert into media (media_type, title, release_status, is_adult, created_at, updated_at) values ('series','Dark','finished',0,'2026-01-01','2026-01-01')"
        )
        con.execute(
            "insert into library_entry (user_id, media_id, status, progress, repeat_count, created_at, updated_at) "
            "values (1,1,'current',2,0,'2026-01-01','2026-01-01')"
        )
        con.commit()
    import asyncio

    asyncio.run(run_migrations(url))
    with closing(sqlite3.connect(db)) as con:
        con.execute("pragma foreign_keys=on")
        # 0014 added the table; later migrations may sit on top of it.
        assert con.execute("select version_num from alembic_version").fetchone()[0] >= "0014"
        assert con.execute("select status, progress from library_entry").fetchall() == [
            ("current", 2)
        ]
        assert con.execute("select count(*) from library_season_score").fetchone() == (0,)
        con.execute(
            "insert into library_season_score (entry_id, season_number, score, created_at, updated_at) "
            "values (1, 1, 80, '2026-01-01', '2026-01-01')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(
                "insert into library_season_score (entry_id, season_number, score, created_at, updated_at) "
                "values (1, 2, 101, '2026-01-01', '2026-01-01')"
            )
        con.execute("delete from library_entry")
        con.commit()
        assert con.execute("select count(*) from library_season_score").fetchone() == (0,)
    command.downgrade(alembic_config(url), "0013")
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select count(*) from library_entry").fetchone() == (0,)
