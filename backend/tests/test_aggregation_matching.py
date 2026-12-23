"""Tests for lumtracker.aggregation.matching."""

from __future__ import annotations

import pytest

from lumtracker.aggregation.matching import (
    best_title_similarity,
    canonical_namespace,
    formats_compatible,
    group_search_results,
    is_plausible_match,
    normalize_title,
    title_similarity,
    years_compatible,
)
from lumtracker.models.enums import MediaFormat, MediaType
from lumtracker.providers.dto import SearchResult


@pytest.mark.parametrize(
    ("provider", "expected"),
    [("jikan", "mal"), ("Jikan", "mal"), ("anilist", "anilist"), (" MangaDex ", "mangadex")],
)
def test_canonical_namespace(provider: str, expected: str) -> None:
    assert canonical_namespace(provider) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Sousou no Frieren", "sousou no frieren"),
        ("  The   Promised Neverland ", "promised neverland"),
        ("A Silent Voice", "silent voice"),
        ("An Example", "example"),
        ("Theatre of Life", "theatre of life"),
        ("Fullmetal Alchemist: Brotherhood", "fullmetal alchemist brotherhood"),
        ("Re:Zero − Starting Life", "re zero starting life"),
        ("Café Étoile", "cafe etoile"),
        ("Frieren's Journey", "frierens journey"),
        ("Ｆｕｌｌ　ｗｉｄｔｈ", "full width"),
        ("Hunter x Hunter (TV)", "hunter x hunter"),
        ("Berserk (Manga)", "berserk"),
        ("Overlord (Light Novel)", "overlord"),
        ("Title (2023)", "title"),
        ("Title (TV) (2023)", "title"),
        ("Title Season 2", "title season 2"),
        ("Title Part 2", "title part 2"),
        ("Title the Animation", "title the animation"),
        ("Title the Movie", "title the movie"),
        ("葬送のフリーレン", "葬送のフリーレン"),
        ("ぼっち・ざ・ろっく！", "ぼっち ざ ろっく"),
        ("鬼滅の刃 (TV)", "鬼滅の刃"),
        ("", ""),
        ("!!!", ""),
    ],
)
def test_normalize_title(raw: str, expected: str) -> None:
    assert normalize_title(raw) == expected


def test_normalize_keeps_voiced_kana() -> None:
    assert "が" in normalize_title("がっこう")


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Frieren", "frieren"),
        ("Fullmetal Alchemist: Brotherhood", "Fullmetal Alchemist Brotherhood"),
        ("Café", "Cafe"),
        ("Naruto (TV)", "Naruto"),
        ("葬送のフリーレン", "葬送のフリーレン"),
    ],
)
def test_similarity_identical_after_normalization(a: str, b: str) -> None:
    assert title_similarity(a, b) == 1.0


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Sousou no Frieren", "Sousou no Frieren"),
        ("Kimetsu no Yaiba", "Kimetsu no Yaiba!"),
        ("One Punch Man", "One-Punch Man"),
        ("Dr. Stone", "Dr Stone"),
        ("Fullmetal Alchemist Brotherhood", "Fullmetal Alchemist: Brotherhood (TV)"),
        ("Death Note", "Note Death"),
    ],
)
def test_similarity_high(a: str, b: str) -> None:
    assert title_similarity(a, b) >= 0.88


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Attack on Titan", "Shingeki no Kyojin"),
        ("Naruto", "Bleach"),
        ("One Piece", "Death Note"),
        ("葬送のフリーレン", "鬼滅の刃"),
    ],
)
def test_similarity_low_for_different_works(a: str, b: str) -> None:
    assert title_similarity(a, b) < 0.6


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Mob Psycho 100", "Mob Psycho 100 II"),
        ("Mob Psycho 100 II", "Mob Psycho 100 III"),
        ("Overlord", "Overlord 2"),
        ("Title Season 2", "Title Season 3"),
        ("Title 2nd Season", "Title 3rd Season"),
        ("Title 2", "Title 3"),
        ("Title", "Title II"),
    ],
)
def test_numeric_mismatch_is_capped(a: str, b: str) -> None:
    assert title_similarity(a, b) <= 0.6


def test_equal_numbers_not_capped() -> None:
    assert title_similarity("Mob Psycho 100", "Mob Psycho 100") == 1.0
    assert title_similarity("Title 2nd Season", "Title 2nd Season!") == 1.0


@pytest.mark.parametrize(("a", "b"), [("", "x"), ("x", ""), ("", ""), ("!!", "abc")])
def test_similarity_empty_is_zero(a: str, b: str) -> None:
    assert title_similarity(a, b) == 0.0


def test_similarity_symmetric() -> None:
    assert title_similarity("Death Note", "Note Death") == title_similarity(
        "Note Death", "Death Note"
    )


def test_best_title_similarity() -> None:
    assert (
        best_title_similarity(
            ["Sousou no Frieren", "Frieren"], ["Frieren: Beyond Journey's End", "frieren"]
        )
        == 1.0
    )
    assert best_title_similarity([], ["a"]) == 0.0
    assert best_title_similarity(["a"], []) == 0.0
    assert best_title_similarity(iter(["Naruto"]), iter(["Naruto"])) == 1.0


@pytest.mark.parametrize(
    ("a", "b", "tol", "expected"),
    [
        (None, 2020, 1, True),
        (2020, None, 1, True),
        (None, None, 1, True),
        (2020, 2020, 1, True),
        (2020, 2021, 1, True),
        (2021, 2020, 1, True),
        (2020, 2022, 1, False),
        (2020, 2022, 2, True),
        (2020, 2021, 0, False),
    ],
)
def test_years_compatible(a: int | None, b: int | None, tol: int, expected: bool) -> None:
    assert years_compatible(a, b, tol) is expected


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        (None, MediaFormat.TV, True),
        (MediaFormat.TV, None, True),
        (MediaFormat.OTHER, MediaFormat.MOVIE, True),
        (MediaFormat.MOVIE, MediaFormat.OTHER, True),
        (MediaFormat.TV, MediaFormat.TV, True),
        (MediaFormat.MUSIC, MediaFormat.MUSIC, True),
        (MediaFormat.TV, MediaFormat.TV_SHORT, True),
        (MediaFormat.TV, MediaFormat.ONA, True),
        (MediaFormat.OVA, MediaFormat.SPECIAL, True),
        (MediaFormat.MANGA, MediaFormat.MANHWA, True),
        (MediaFormat.MANHUA, MediaFormat.WEBTOON, True),
        (MediaFormat.TV, MediaFormat.MOVIE, False),
        (MediaFormat.TV, MediaFormat.OVA, False),
        (MediaFormat.MOVIE, MediaFormat.SPECIAL, False),
        (MediaFormat.MANGA, MediaFormat.NOVEL, False),
        (MediaFormat.MANGA, MediaFormat.ONE_SHOT, False),
        (MediaFormat.MUSIC, MediaFormat.TV, False),
    ],
)
def test_formats_compatible(a: MediaFormat | None, b: MediaFormat | None, expected: bool) -> None:
    assert formats_compatible(a, b) is expected
    assert formats_compatible(b, a) is expected


def test_is_plausible_match_basic() -> None:
    assert is_plausible_match(["Sousou no Frieren"], ["sousou no frieren"])
    assert not is_plausible_match(["Naruto"], ["Bleach"])
    assert not is_plausible_match([], ["Bleach"])


def test_is_plausible_match_cross_language_needs_alias() -> None:
    assert not is_plausible_match(["Attack on Titan"], ["Shingeki no Kyojin"])
    assert is_plausible_match(["Attack on Titan", "Shingeki no Kyojin"], ["Shingeki no Kyojin"])


def test_is_plausible_match_guards() -> None:
    assert is_plausible_match(["Naruto"], ["Naruto"], a_year=2002, b_year=2003)
    assert not is_plausible_match(["Naruto"], ["Naruto"], a_year=2002, b_year=2010)
    assert not is_plausible_match(
        ["Naruto"], ["Naruto"], a_format=MediaFormat.TV, b_format=MediaFormat.MOVIE
    )
    assert is_plausible_match(
        ["Naruto"], ["Naruto"], a_format=MediaFormat.TV, b_format=MediaFormat.ONA
    )
    assert not is_plausible_match(["Mob Psycho 100"], ["Mob Psycho 100 II"])


def test_is_plausible_match_threshold() -> None:
    assert is_plausible_match(["Naruto Shippuden"], ["Naruto Shippuuden"], threshold=0.9)
    assert not is_plausible_match(["Naruto"], ["Naruto Shippuden"], threshold=0.99)


def _r(
    provider: str,
    ext: str,
    title: str,
    year: int | None = None,
    fmt: MediaFormat | None = None,
) -> SearchResult:
    return SearchResult(
        provider=provider,
        external_id=ext,
        media_type=MediaType.ANIME,
        title=title,
        year=year,
        format=fmt,
    )


def test_group_empty() -> None:
    assert group_search_results([]) == []


def test_group_across_providers() -> None:
    a1 = _r("anilist", "1", "Sousou no Frieren", 2023, MediaFormat.TV)
    j1 = _r("jikan", "2", "Sousou no Frieren", 2023, MediaFormat.TV)
    a2 = _r("anilist", "3", "Naruto", 2002)
    j2 = _r("jikan", "4", "Naruto", 2002)
    groups = group_search_results([a1, a2, j1, j2])
    assert groups == [[a1, j1], [a2, j2]]


def test_group_same_provider_never_merged() -> None:
    a = _r("anilist", "1", "Frieren")
    b = _r("anilist", "2", "Frieren: Side Story")
    c = _r("anilist", "3", "Frieren")
    assert group_search_results([a, b, c]) == [[a], [b], [c]]


def test_group_skips_group_with_same_provider_and_joins_later_one() -> None:
    a1 = _r("anilist", "1", "Naruto")
    a2 = _r("anilist", "2", "Naruto")
    j = _r("jikan", "3", "Naruto")
    assert group_search_results([a1, a2, j]) == [[a1, j], [a2]]


def test_group_respects_guards() -> None:
    a = _r("anilist", "1", "Mob Psycho 100", 2016, MediaFormat.TV)
    j_seq = _r("jikan", "2", "Mob Psycho 100 II", 2019, MediaFormat.TV)
    j_year = _r("mangadex", "3", "Mob Psycho 100", 2010, MediaFormat.TV)
    j_fmt = _r("kitsu", "4", "Mob Psycho 100", 2016, MediaFormat.MOVIE)
    assert group_search_results([a, j_seq, j_year, j_fmt]) == [[a], [j_seq], [j_year], [j_fmt]]


def test_group_matches_against_any_member_and_is_deterministic() -> None:
    a = _r("anilist", "1", "Death Note")
    j = _r("jikan", "2", "Death Note!")
    m = _r("mangadex", "3", "death note")
    items = [a, j, m]
    first = group_search_results(items)
    assert first == [[a, j, m]]
    assert group_search_results(items) == first
    assert group_search_results(items, threshold=1.0) == [[a, j, m]]


def test_group_threshold_splits() -> None:
    a = _r("anilist", "1", "Naruto Shippuden")
    j = _r("jikan", "2", "Naruto Shippuuden")
    assert group_search_results([a, j], threshold=0.99) == [[a], [j]]
    assert group_search_results([a, j], threshold=0.9) == [[a, j]]


def test_group_search_results_merges_on_shared_mal_id_despite_different_titles() -> None:
    from lumtracker.models.enums import MediaType
    from lumtracker.providers.dto import SearchResult

    anilist = SearchResult(
        provider="anilist",
        external_id="16498",
        media_type=MediaType.ANIME,
        title="Shingeki no Kyojin",
        cross_references={"mal": "16498"},
    )
    jikan = SearchResult(
        provider="jikan",
        external_id="16498",
        media_type=MediaType.ANIME,
        title="Attack on Titan",
        cross_references={"mal": "16498"},
    )
    other = SearchResult(
        provider="jikan", external_id="1", media_type=MediaType.ANIME, title="Cowboy Bebop"
    )
    groups = group_search_results([anilist, jikan, other])
    assert [[r.provider for r in g] for g in groups] == [["anilist", "jikan"], ["jikan"]]
