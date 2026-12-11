"""Franchise grouping: ordering, cycles, disconnected works, per-user progress, size cap."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lumtracker.franchise import service
from lumtracker.franchise.service import PartInfo, order_parts
from lumtracker.models import (
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaRelation,
    MediaType,
    RelationType,
)

R = RelationType


def run(c: TestClient, fn: Any) -> Any:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def go() -> Any:
        async with factory() as s:
            out = await fn(s)
            await s.commit()
            return out

    return c.portal.call(go)  # type: ignore[union-attr]


def info(*dates: date | None) -> dict[int, PartInfo]:
    return {i: PartInfo(i, f"M{i}", d) for i, d in enumerate(dates, start=1)}


# --- pure ordering -----------------------------------------------------------------------


def test_chain_beats_start_date() -> None:
    # 1 -> 2 -> 3 by sequel links although the dates are reversed.
    parts = info(date(2020, 1, 1), date(2010, 1, 1), date(2000, 1, 1))
    assert order_parts(parts, [(2, 1, R.SEQUEL), (2, 3, R.PREQUEL)]) == [3, 2, 1]
    assert order_parts(parts, [(1, 2, R.SEQUEL), (2, 3, R.SEQUEL)]) == [1, 2, 3]


def test_unconstrained_parts_by_date_then_id_with_unknown_last() -> None:
    parts = info(None, date(2015, 1, 1), date(2010, 1, 1), None)
    assert order_parts(parts, [(1, 2, R.SIDE_STORY)]) == [3, 2, 1, 4]


def test_cycle_is_broken_deterministically() -> None:
    parts = info(date(2001, 1, 1), date(2000, 1, 1), date(2002, 1, 1))
    edges = [(1, 2, R.SEQUEL), (2, 1, R.SEQUEL), (2, 3, R.SEQUEL)]
    order = order_parts(parts, edges)
    assert sorted(order) == [1, 2, 3]
    assert order == order_parts(parts, list(reversed(edges)))
    assert order[0] == 2  # best (earliest) member of the cycle goes first


def test_ignores_self_unknown_and_duplicate_edges() -> None:
    parts = info(None, None)
    edges = [(1, 1, R.SEQUEL), (1, 9, R.SEQUEL), (2, 1, R.SEQUEL), (2, 1, R.SEQUEL)]
    assert order_parts(parts, edges) == [2, 1]


# --- API ---------------------------------------------------------------------------------


def seed(c: TestClient, relations: list[tuple[int, int, RelationType]], n: int = 4) -> None:
    async def fn(s: Any) -> None:
        for i in range(1, n + 1):
            s.add(
                Media(
                    id=i,
                    media_type=MediaType.MANGA if i == 4 else MediaType.ANIME,
                    title=f"Work {i}",
                    start_date=date(2000 + i, 1, 1),
                )
            )
        await s.flush()
        for a, b, k in relations:
            s.add(MediaRelation(source_id=a, target_id=b, relation_type=k))

    run(c, fn)


def track(c: TestClient, media_id: int, status: LibraryStatus, progress: int = 0) -> None:
    async def fn(s: Any) -> None:
        from sqlalchemy import select

        from lumtracker.models import User

        uid = await s.scalar(select(User.id).order_by(User.id))
        s.add(LibraryEntry(user_id=uid, media_id=media_id, status=status, progress=progress))

    run(c, fn)


def test_four_work_franchise_in_order(auth_client: TestClient) -> None:
    # Work 3 is the first season (prequel of 1 by data), 4 a manga adaptation.
    seed(
        auth_client,
        [
            (1, 2, R.SEQUEL),
            (2, 1, R.PREQUEL),
            (3, 1, R.SEQUEL),
            (1, 3, R.PREQUEL),
            (2, 4, R.ADAPTATION),
        ],
    )
    r = auth_client.get("/api/media/2/franchise")
    assert r.status_code == 200
    body = r.json()
    assert [p["media"]["id"] for p in body["parts"]] == [3, 1, 2, 4]
    assert [p["position"] for p in body["parts"]] == [1, 2, 3, 4]
    assert [p["is_current"] for p in body["parts"]] == [False, False, True, False]
    assert body["title"] == "Work 3"
    assert body["size"] == 4 and not body["truncated"]
    # Same franchise from every member.
    other = auth_client.get("/api/media/4/franchise").json()
    assert [p["media"]["id"] for p in other["parts"]] == [3, 1, 2, 4]


def test_per_user_progress(auth_client: TestClient) -> None:
    seed(auth_client, [(1, 2, R.SEQUEL), (2, 3, R.SEQUEL)], n=3)
    track(auth_client, 1, LibraryStatus.COMPLETED, 12)
    track(auth_client, 2, LibraryStatus.CURRENT, 3)
    body = auth_client.get("/api/media/1/franchise").json()
    lib = [p["library"] for p in body["parts"]]
    assert lib[0]["status"] == "completed" and lib[0]["progress"] == 12
    assert lib[1]["status"] == "current" and lib[1]["progress"] == 3
    assert lib[2] is None
    assert body["completed_parts"] == 1


def test_other_users_progress_not_leaked(auth_client: TestClient) -> None:
    seed(auth_client, [(1, 2, R.SEQUEL)], n=2)

    async def other(s: Any) -> None:
        from lumtracker.models import User

        u = User(username="bob", password_hash="x")
        s.add(u)
        await s.flush()
        s.add(LibraryEntry(user_id=u.id, media_id=1, status=LibraryStatus.COMPLETED, progress=9))

    run(auth_client, other)
    body = auth_client.get("/api/media/1/franchise").json()
    assert all(p["library"] is None for p in body["parts"])


def test_disconnected_and_excluded_relations(auth_client: TestClient) -> None:
    # 1-2 related; 3 connected to 1 only by a `character` relation: not the same franchise.
    seed(auth_client, [(1, 2, R.SEQUEL), (1, 3, R.CHARACTER), (3, 4, R.OTHER)])
    assert [
        p["media"]["id"] for p in auth_client.get("/api/media/1/franchise").json()["parts"]
    ] == [1, 2]
    alone = auth_client.get("/api/media/3/franchise").json()
    assert [p["media"]["id"] for p in alone["parts"]] == [3]
    assert alone["size"] == 1


def test_unknown_media_is_404(auth_client: TestClient) -> None:
    assert auth_client.get("/api/media/999/franchise").status_code == 404


def test_requires_auth(client: TestClient) -> None:
    assert client.get("/api/media/1/franchise").status_code in (401, 403)
    assert client.get("/api/library/franchises").status_code in (401, 403)


def test_size_cap(auth_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "MAX_FRANCHISE_SIZE", 3)
    seed(auth_client, [(1, 2, R.SEQUEL), (2, 3, R.SEQUEL), (3, 4, R.SEQUEL)])
    body = auth_client.get("/api/media/1/franchise").json()
    assert [p["media"]["id"] for p in body["parts"]] == [1, 2, 3]  # nearest first
    assert body["truncated"] is True and body["size"] == 4


def test_graph_component_limit_exact_fit() -> None:
    g = service.Graph([(1, 2, R.SEQUEL), (2, 3, R.SEQUEL)])
    assert g.component(1, 3) == ([1, 2, 3], False)
    assert g.component(1, 2) == ([1, 2], True)


# --- grouped library ---------------------------------------------------------------------


def test_library_grouped_by_franchise(auth_client: TestClient) -> None:
    seed(auth_client, [(1, 2, R.SEQUEL), (3, 1, R.SEQUEL), (2, 4, R.ADAPTATION)], n=5)
    # Track 4, 2 and 3 but not 1: 3 -> 1 -> 2 still orders through the untracked part.
    track(auth_client, 4, LibraryStatus.PLANNING)
    track(auth_client, 2, LibraryStatus.CURRENT)
    track(auth_client, 3, LibraryStatus.COMPLETED)
    track(auth_client, 5, LibraryStatus.PLANNING)
    r = auth_client.get("/api/library/franchises?sort=title")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2
    first, second = body["items"]
    assert [e["media"]["id"] for e in first["entries"]] == [3, 2, 4]
    assert first["size"] == 4 and first["title"] == "Work 3"
    assert first["key"] == 1
    assert [e["media"]["id"] for e in second["entries"]] == [5]
    assert second["size"] == 1


def test_library_grouping_filters_and_paging(auth_client: TestClient) -> None:
    seed(auth_client, [(1, 2, R.SEQUEL)], n=4)
    for i, st in [
        (1, LibraryStatus.COMPLETED),
        (2, LibraryStatus.CURRENT),
        (3, LibraryStatus.CURRENT),
        (4, LibraryStatus.CURRENT),
    ]:
        track(auth_client, i, st)
    cur = auth_client.get("/api/library/franchises?status=current&sort=title").json()
    assert [[e["media"]["id"] for e in g["entries"]] for g in cur["items"]] == [[2], [3], [4]]
    page = auth_client.get("/api/library/franchises?sort=title&limit=1&offset=1").json()
    assert page["total"] == 3 and [g["key"] for g in page["items"]] == [3]
    # The plain listing is untouched.
    assert auth_client.get("/api/library").json()["total"] == 4


def test_library_grouping_empty(auth_client: TestClient) -> None:
    assert auth_client.get("/api/library/franchises").json()["items"] == []
