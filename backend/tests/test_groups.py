"""Library groups: CRUD, isolation, uniqueness, order, aggregate progress, suggest, backup."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from conftest import PASSWORD
from lumtracker.db import run_migrations_sync
from lumtracker.groups import service
from lumtracker.groups.service import GroupError, aggregate_progress
from lumtracker.models import (
    LibraryEntry,
    LibraryGroup,
    LibraryGroupMember,
    Media,
    MediaFormat,
    MediaRelation,
    MediaType,
    RelationType,
)
from portability_fakes import World, install

Seed = Callable[..., int]


@pytest.fixture
def seed(auth_client: TestClient) -> Seed:
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    def make(
        title: str,
        *,
        units: int | None = 12,
        fmt: MediaFormat = MediaFormat.TV,
        media_type: MediaType = MediaType.ANIME,
        start: date | None = None,
    ) -> int:
        async def run() -> int:
            async with factory() as s:
                media = Media(
                    media_type=media_type,
                    title=title,
                    format=fmt,
                    unit_count=units,
                    start_date=start,
                )
                s.add(media)
                await s.commit()
                return media.id

        return int(auth_client.portal.call(run))  # type: ignore[union-attr]

    return make


def add(c: TestClient, media_id: int, **fields: Any) -> int:
    r = c.post("/api/library", json={"media_id": media_id, **fields})
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def titles(group: dict[str, Any]) -> list[str]:
    return [m["entry"]["media"]["title"] for m in group["members"]]


def create(c: TestClient, name: str, *entry_ids: int, **extra: Any) -> dict[str, Any]:
    r = c.post(
        "/api/groups",
        json={"name": name, "members": [{"entry_id": e} for e in entry_ids], **extra},
    )
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body


@pytest.fixture
def three(auth_client: TestClient, seed: Seed) -> tuple[int, int, int]:
    """Three library entries (S1, S2, Movie) of 12, 12 and 1 units."""
    ids = [
        add(auth_client, seed("S1", units=12), progress=12, status="completed"),
        add(auth_client, seed("S2", units=12), progress=6, status="current"),
        add(auth_client, seed("Movie", units=1, fmt=MediaFormat.MOVIE), status="planning"),
    ]
    return ids[0], ids[1], ids[2]


# --- CRUD ------------------------------------------------------------------------------


def test_create_list_get_rename_delete(
    auth_client: TestClient, three: tuple[int, int, int]
) -> None:
    s1, s2, movie = three
    g = create(auth_client, "  My   Series ", s1, s2)
    assert g["name"] == "My Series" and g["member_count"] == 2
    assert [m["position"] for m in g["members"]] == [0, 1]
    listed = auth_client.get("/api/groups").json()["items"]
    assert [x["id"] for x in listed] == [g["id"]]
    assert auth_client.get(f"/api/groups/{g['id']}").json()["name"] == "My Series"

    r = auth_client.patch(f"/api/groups/{g['id']}", json={"name": "Renamed"})
    assert r.status_code == 200 and r.json()["name"] == "Renamed"
    assert auth_client.patch(f"/api/groups/{g['id']}", json={"name": "   "}).status_code == 400

    assert auth_client.delete(f"/api/groups/{g['id']}").status_code == 204
    assert auth_client.get(f"/api/groups/{g['id']}").status_code == 404
    # Deleting a group never deletes entries.
    assert auth_client.get("/api/library").json()["total"] == 3
    assert auth_client.post("/api/groups", json={"name": ""}).status_code == 400
    assert movie  # silence unused


def test_add_remove_members_label_and_position(
    auth_client: TestClient, three: tuple[int, int, int]
) -> None:
    s1, s2, movie = three
    g = create(auth_client, "G", s1)
    gid = g["id"]
    r = auth_client.post(f"/api/groups/{gid}/members", json={"entry_id": movie, "label": " Movie "})
    assert r.status_code == 201 and titles(r.json()) == ["S1", "Movie"]
    assert r.json()["members"][1]["label"] == "Movie"
    r = auth_client.post(f"/api/groups/{gid}/members", json={"entry_id": s2, "position": 1})
    assert titles(r.json()) == ["S1", "S2", "Movie"]
    assert [m["position"] for m in r.json()["members"]] == [0, 1, 2]

    r = auth_client.patch(f"/api/groups/{gid}/members/{s2}", json={"label": "Season 2"})
    assert r.json()["members"][1]["label"] == "Season 2"
    r = auth_client.patch(f"/api/groups/{gid}/members/{s2}", json={"label": None})
    assert r.json()["members"][1]["label"] is None

    r = auth_client.delete(f"/api/groups/{gid}/members/{s2}")
    assert titles(r.json()) == ["S1", "Movie"]
    assert [m["position"] for m in r.json()["members"]] == [0, 1]
    assert auth_client.delete(f"/api/groups/{gid}/members/{s2}").status_code == 404
    assert auth_client.get("/api/library").json()["total"] == 3  # the entry stays


def test_entry_belongs_to_at_most_one_group(
    auth_client: TestClient, three: tuple[int, int, int]
) -> None:
    s1, s2, _ = three
    a = create(auth_client, "A", s1)
    b = create(auth_client, "B", s2)
    r = auth_client.post(f"/api/groups/{b['id']}/members", json={"entry_id": s1})
    assert r.status_code == 409 and "another group" in r.json()["error"]["message"]
    r = auth_client.post(f"/api/groups/{a['id']}/members", json={"entry_id": s1})
    assert r.status_code == 409 and "already in this group" in r.json()["error"]["message"]
    assert (
        auth_client.post(
            "/api/groups", json={"name": "C", "members": [{"entry_id": s1}]}
        ).status_code
        == 409
    )
    # The failed create left nothing behind.
    assert [g["name"] for g in auth_client.get("/api/groups").json()["items"]] == ["A", "B"]
    # Free again after leaving.
    auth_client.delete(f"/api/groups/{a['id']}/members/{s1}")
    assert (
        auth_client.post(f"/api/groups/{b['id']}/members", json={"entry_id": s1}).status_code == 201
    )


def test_reorder(auth_client: TestClient, three: tuple[int, int, int]) -> None:
    s1, s2, movie = three
    g = create(auth_client, "G", s1, s2, movie)
    r = auth_client.put(f"/api/groups/{g['id']}/order", json={"entry_ids": [movie, s1, s2]})
    assert r.status_code == 200 and titles(r.json()) == ["Movie", "S1", "S2"]
    assert titles(auth_client.get(f"/api/groups/{g['id']}").json()) == ["Movie", "S1", "S2"]
    for bad in ([s1, s2], [s1, s1, s2, movie], [s1, s2, 9999]):
        assert (
            auth_client.put(f"/api/groups/{g['id']}/order", json={"entry_ids": bad}).status_code
            == 400
        )


def test_cover_must_be_a_member_and_resets(
    auth_client: TestClient, seed: Seed, three: tuple[int, int, int]
) -> None:
    s1, s2, movie = three
    media = {e["id"]: e["media"]["id"] for e in auth_client.get("/api/library").json()["items"]}
    g = create(auth_client, "G", s1, s2)
    assert g["cover_media_id"] is None
    r = auth_client.patch(f"/api/groups/{g['id']}", json={"cover_media_id": media[s2]})
    assert r.json()["cover_media_id"] == media[s2]
    assert (
        auth_client.patch(
            f"/api/groups/{g['id']}", json={"cover_media_id": media[movie]}
        ).status_code
        == 400
    )
    # Removing the cover member clears the cover.
    r = auth_client.delete(f"/api/groups/{g['id']}/members/{s2}")
    assert r.json()["cover_media_id"] is None
    r = auth_client.patch(f"/api/groups/{g['id']}", json={"cover_media_id": None})
    assert r.status_code == 200
    ok = create(auth_client, "H", movie, cover_media_id=media[movie])
    assert ok["cover_media_id"] == media[movie]


def test_deleting_an_entry_removes_it_from_its_group(
    auth_client: TestClient, three: tuple[int, int, int]
) -> None:
    s1, s2, _ = three
    g = create(auth_client, "G", s1, s2)
    assert auth_client.delete(f"/api/library/{s1}").status_code == 204
    assert titles(auth_client.get(f"/api/groups/{g['id']}").json()) == ["S2"]


# --- isolation -------------------------------------------------------------------------


def test_users_cannot_see_or_touch_each_others_groups(
    auth_client: TestClient, seed: Seed, three: tuple[int, int, int]
) -> None:
    s1, s2, _ = three
    mine = create(auth_client, "Mine", s1)
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as bob:
        bob.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
        assert bob.get("/api/groups").json()["items"] == []
        gid = mine["id"]
        assert bob.get(f"/api/groups/{gid}").status_code == 404
        assert bob.patch(f"/api/groups/{gid}", json={"name": "x"}).status_code == 404
        assert bob.delete(f"/api/groups/{gid}").status_code == 404
        assert bob.post(f"/api/groups/{gid}/members", json={"entry_id": s2}).status_code == 404
        assert bob.put(f"/api/groups/{gid}/order", json={"entry_ids": [s1]}).status_code == 404
        # Bob cannot put Alice's entries into his own group ...
        r = bob.post("/api/groups", json={"name": "Steal", "members": [{"entry_id": s2}]})
        assert r.status_code == 404
        # ... but can group his own entry of the same media.
        theirs = add(bob, auth_client.get(f"/api/library/{s1}").json()["media"]["id"])
        assert create(bob, "Bobs", theirs)["member_count"] == 1
        assert [g["name"] for g in bob.get("/api/groups").json()["items"]] == ["Bobs"]
        assert bob.get("/api/groups/library").json()["total"] == 1
    assert [g["name"] for g in auth_client.get("/api/groups").json()["items"]] == ["Mine"]


def test_groups_require_authentication(auth_client: TestClient) -> None:
    with TestClient(auth_client.app) as anon:
        for method, url in [
            ("GET", "/api/groups"),
            ("POST", "/api/groups"),
            ("GET", "/api/groups/library"),
            ("POST", "/api/groups/suggest?media_id=1"),
            ("GET", "/api/groups/1"),
        ]:
            assert anon.request(method, url, json={}).status_code == 401


# --- aggregate progress ----------------------------------------------------------------


def test_aggregate_progress(auth_client: TestClient, three: tuple[int, int, int]) -> None:
    s1, s2, movie = three
    g = create(auth_client, "G", s1, s2, movie)
    # 12 + 6 + 0 of 12 + 12 + 1
    assert (g["completed_units"], g["total_units"]) == (18, 25)
    assert g["completed_members"] == 1 and g["unknown_total_members"] == 0
    auth_client.patch(f"/api/library/{movie}", json={"status": "completed"})
    g = auth_client.get(f"/api/groups/{g['id']}").json()
    assert (g["completed_units"], g["total_units"]) == (19, 25)
    assert g["completed_members"] == 2


def test_aggregate_ignores_members_with_unknown_totals(auth_client: TestClient, seed: Seed) -> None:
    known = add(auth_client, seed("Known", units=10), progress=4)
    unknown = add(auth_client, seed("Unknown", units=None), progress=7)
    g = create(auth_client, "G", known, unknown)
    assert (g["completed_units"], g["total_units"], g["unknown_total_members"]) == (4, 10, 1)


def test_aggregate_progress_caps_at_total() -> None:
    media = Media(media_type=MediaType.ANIME, title="m", unit_count=3)
    entry = LibraryEntry(progress=9, media=media)
    assert aggregate_progress([entry]).completed_units == 3
    assert aggregate_progress([]).total_units == 0


# --- grouped library -------------------------------------------------------------------


def test_grouped_library_collapses_groups(
    auth_client: TestClient, seed: Seed, three: tuple[int, int, int]
) -> None:
    s1, s2, movie = three
    loose = add(auth_client, seed("Loose"), status="dropped")
    g = create(auth_client, "G", s2, s1)
    auth_client.patch(f"/api/library/{movie}", json={"notes": "touch"})
    r = auth_client.get("/api/groups/library", params={"sort": "title", "limit": 10}).json()
    assert r["total"] == 3  # Loose, Movie, G (placed at its first match, S1)
    kinds = [
        (i["kind"], i["group"]["name"] if i["kind"] == "group" else i["entry"]["id"])
        for i in r["items"]
    ]
    assert kinds == [("entry", loose), ("entry", movie), ("group", "G")]
    group = r["items"][2]["group"]
    assert group["id"] == g["id"] and titles(group) == ["S2", "S1"]
    assert group["member_count"] == 2 and (group["completed_units"], group["total_units"]) == (
        18,
        24,
    )
    # Paging counts items, not entries.
    page = auth_client.get(
        "/api/groups/library", params={"sort": "title", "limit": 1, "offset": 1}
    ).json()
    assert page["total"] == 3 and [i["kind"] for i in page["items"]] == ["entry"]


def test_grouped_library_filters_members_but_keeps_totals(
    auth_client: TestClient, three: tuple[int, int, int]
) -> None:
    s1, s2, _ = three
    create(auth_client, "G", s1, s2)
    r = auth_client.get("/api/groups/library", params={"status": "current"}).json()
    assert r["total"] == 1
    group = r["items"][0]["group"]
    assert titles(group) == ["S2"] and group["member_count"] == 2
    assert group["total_units"] == 24
    assert auth_client.get("/api/groups/library", params={"status": "dropped"}).json()["total"] == 0


# --- suggest ---------------------------------------------------------------------------


def seed_franchise(c: TestClient, seed: Seed) -> list[int]:
    s1 = seed("S1", start=date(2015, 1, 1))
    s2 = seed("S2", start=date(2016, 1, 1))
    movie = seed("Movie", fmt=MediaFormat.MOVIE, units=1, start=date(2017, 1, 1))
    ova = seed("OVA", fmt=MediaFormat.OVA, units=2, start=date(2018, 1, 1))
    unrelated = seed("Other")
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def link() -> None:
        async with factory() as s:
            s.add(MediaRelation(source_id=s1, target_id=s2, relation_type=RelationType.SEQUEL))
            s.add(MediaRelation(source_id=s2, target_id=movie, relation_type=RelationType.SEQUEL))
            s.add(MediaRelation(source_id=s2, target_id=ova, relation_type=RelationType.SIDE_STORY))
            await s.commit()

    c.portal.call(link)  # type: ignore[union-attr]
    return [s1, s2, movie, ova, unrelated]


def test_suggest_from_franchise(auth_client: TestClient, seed: Seed) -> None:
    s1, s2, movie, ova, other = seed_franchise(auth_client, seed)
    e1 = add(auth_client, s1)
    e2 = add(auth_client, s2)
    emovie = add(auth_client, movie)
    add(auth_client, other)  # tracked but not in the franchise; the OVA is untracked
    create(auth_client, "Existing", e2)
    r = auth_client.post("/api/groups/suggest", params={"media_id": movie})
    assert r.status_code == 200
    body = r.json()
    assert [c["entry"]["id"] for c in body["candidates"]] == [e1, e2, emovie]
    assert [c["suggested_label"] for c in body["candidates"]] == ["Season 1", "Season 2", "Movie"]
    assert [c["group_id"] is not None for c in body["candidates"]] == [False, True, False]
    # Nothing was created by suggesting.
    assert len(auth_client.get("/api/groups").json()["items"]) == 1
    assert auth_client.post("/api/groups/suggest", params={"media_id": 99999}).status_code == 404
    assert auth_client.post("/api/groups/suggest").status_code == 422
    # A work with no relations is a franchise of itself.
    alone = auth_client.post("/api/groups/suggest", params={"media_id": other}).json()
    assert len(alone["candidates"]) == 1
    assert ova


def test_suggest_labels() -> None:
    def entry(fmt: MediaFormat | None) -> LibraryEntry:
        return LibraryEntry(media=Media(media_type=MediaType.ANIME, title="t", format=fmt))

    labels = service.suggest_labels(
        [
            entry(MediaFormat.TV),
            entry(MediaFormat.MOVIE),
            entry(MediaFormat.TV),
            entry(MediaFormat.OVA),
            entry(MediaFormat.MANGA),
            entry(None),
        ]
    )
    assert labels == ["Season 1", "Movie", "Season 2", "OVA", "Manga", None]


def test_service_errors_carry_codes() -> None:
    err = GroupError("x", "msg")
    assert err.code == "x" and str(err) == "msg"
    with pytest.raises(GroupError):
        service.clean_name("  ")
    with pytest.raises(GroupError):
        service.clean_label("x" * 101)
    assert service.clean_label("  ") is None


# --- migration -------------------------------------------------------------------------


def test_migration_on_populated_database(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'old.db'}"
    run_migrations_sync(url, "0013")
    with closing(sqlite3.connect(tmp_path / "old.db")) as conn:
        conn.execute(
            "INSERT INTO user (id, username, is_admin, is_active, created_at)"
            " VALUES (1, 'a', 1, 1, '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO media (id, media_type, release_status, title, is_adult, created_at,"
            " updated_at) VALUES (1, 'anime', 'finished', 'M', 0, '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO library_entry (id, user_id, media_id, status, progress, repeat_count,"
            " created_at, updated_at) VALUES (1, 1, 1, 'planning', 0, 0, '2026-01-01',"
            " '2026-01-01')"
        )
        conn.commit()
    run_migrations_sync(url)
    with closing(sqlite3.connect(tmp_path / "old.db")) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        assert conn.execute("SELECT count(*) FROM library_entry").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM library_group").fetchone() == (0,)
        conn.execute(
            "INSERT INTO library_group (id, user_id, name, created_at, updated_at)"
            " VALUES (1, 1, 'G', '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO library_group_member (group_id, entry_id, position) VALUES (1, 1, 0)"
        )
        with pytest.raises(sqlite3.IntegrityError):  # entry_id is unique
            conn.execute(
                "INSERT INTO library_group (id, user_id, name, created_at, updated_at)"
                " VALUES (2, 1, 'H', '2026-01-01', '2026-01-01')"
            )
            conn.execute(
                "INSERT INTO library_group_member (group_id, entry_id, position) VALUES (2, 1, 0)"
            )
        conn.execute("DELETE FROM library_entry")
        assert conn.execute("SELECT count(*) FROM library_group_member").fetchone() == (0,)
        conn.execute("DELETE FROM user")
        assert conn.execute("SELECT count(*) FROM library_group").fetchone() == (0,)


# --- backup ----------------------------------------------------------------------------


@pytest.fixture
def backup_client(auth_client: TestClient) -> Iterator[TestClient]:
    install(auth_client, World())
    yield auth_client


def wipe(c: TestClient) -> None:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> None:
        async with factory() as s:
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
    body: dict[str, Any] = r.json()
    return body


def group_state(c: TestClient) -> list[tuple[str, list[tuple[str, str | None]], str | None]]:
    out = []
    for g in c.get("/api/groups").json()["items"]:
        cover = next(
            (
                m["entry"]["media"]["title"]
                for m in g["members"]
                if m["entry"]["media"]["id"] == g["cover_media_id"]
            ),
            None,
        )
        out.append(
            (g["name"], [(m["entry"]["media"]["title"], m["label"]) for m in g["members"]], cover)
        )
    return out


def test_backup_round_trip_with_groups(backup_client: TestClient, seed: Seed) -> None:
    from portability_fakes import seed_media

    c = backup_client
    a = seed_media(c, "Alpha", {"mal": "1"})
    b = seed_media(c, "Beta", {"mal": "2"})
    d = seed_media(c, "Gamma", {"mal": "3"})
    ea, eb, ed = add(c, a), add(c, b), add(c, d)
    create(c, "Series", ed, ea, cover_media_id=d)
    g = create(c, "Other", eb)
    c.patch(f"/api/groups/{g['id']}/members/{eb}", json={"label": "OVA"})
    c.patch(
        f"/api/groups/{c.get('/api/groups').json()['items'][1]['id']}/members/{ea}",
        json={"label": "S1"},
    )
    before_state = group_state(c)
    doc = c.get("/api/export").json()
    assert [grp["name"] for grp in doc["groups"]] == ["Series", "Other"]
    assert [m["entry_index"] for m in doc["groups"][0]["members"]] == [2, 0]

    wipe(c)  # entries gone, which also drops the groups' memberships
    assert c.get("/api/groups").json()["items"][0]["member_count"] == 0
    report = restore(c, doc)
    assert report["created"] == 3 and report["groups_restored"] == 2
    # Groups were matched by name: nothing duplicated, members restored in order.
    assert group_state(c) == before_state
    again = restore(c, doc, on_conflict="overwrite")
    assert again["groups_restored"] == 0
    assert group_state(c) == before_state
    assert c.get("/api/export").json()["groups"] == doc["groups"]


def test_backup_restores_groups_into_an_empty_account(backup_client: TestClient) -> None:
    from portability_fakes import seed_media

    c = backup_client
    ids = [add(c, seed_media(c, t, {"mal": str(n)})) for n, t in enumerate(["A", "B"], start=1)]
    create(c, "G", *ids)
    doc = c.get("/api/export").json()
    wipe(c)
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def drop_groups() -> None:
        async with factory() as s:
            await s.execute(delete(LibraryGroupMember))
            await s.execute(delete(LibraryGroup))
            await s.commit()

    c.portal.call(drop_groups)  # type: ignore[union-attr]
    assert c.get("/api/groups").json()["items"] == []
    assert restore(c, doc)["groups_restored"] == 1
    assert group_state(c) == [("G", [("A", None), ("B", None)], None)]


def test_backup_without_groups_still_restores_and_bad_group_is_rejected(
    backup_client: TestClient,
) -> None:
    c = backup_client
    doc = c.get("/api/export").json()
    doc.pop("groups")
    assert restore(c, doc)["groups_restored"] == 0
    doc["groups"] = [{"name": "X", "members": [{"entry_index": 5}]}]
    r = c.post(
        "/api/import/backup",
        data={"source": "backup"},
        files={"file": ("b.json", json.dumps(doc).encode())},
    )
    assert r.status_code == 422 and "groups.0" in r.text


def test_restore_skips_entries_already_in_another_group(backup_client: TestClient) -> None:
    from portability_fakes import seed_media

    c = backup_client
    e = add(c, seed_media(c, "A", {"mal": "1"}))
    create(c, "Mine", e)
    doc = c.get("/api/export").json()
    doc["groups"][0]["name"] = "Renamed"
    report = restore(c, doc)
    assert report["groups_restored"] == 1  # the empty group was created
    assert any("already in another group" in w for w in report["warnings"])
    assert group_state(c)[0][0] == "Mine" and len(group_state(c)) == 2
