"""Tests for the pure merge logic and the refresh policy."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from lumtracker.aggregation.merge import FieldPriorities, merge_details, merge_units
from lumtracker.aggregation.policy import RefreshKind, RefreshPolicy
from lumtracker.config import AggregationSettings
from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    MediaType,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.providers.dto import (
    CreditDTO,
    ImageDTO,
    MediaDetails,
    RelationDTO,
    TagDTO,
    TitleDTO,
    UnitInfo,
)

PRIO = FieldPriorities(default=("anilist", "jikan", "mangadex"))


def d(provider: str, **kw: object) -> MediaDetails:
    base: dict[str, object] = {
        "provider": provider,
        "external_id": f"{provider}-1",
        "media_type": MediaType.ANIME,
        "title": f"{provider} title",
    }
    return MediaDetails(**{**base, **kw})  # type: ignore[arg-type]


# --- FieldPriorities ------------------------------------------------------------------


def test_ranked_uses_default_then_name() -> None:
    assert PRIO.ranked("title", ["mangadex", "zzz", "anilist"]) == ["anilist", "mangadex", "zzz"]


def test_override_puts_listed_providers_first_rest_follow_default() -> None:
    prio = FieldPriorities(("anilist", "jikan"), {"description": ["jikan"]})
    assert prio.ranked("description", ["anilist", "jikan", "mangadex"]) == [
        "jikan",
        "anilist",
        "mangadex",
    ]
    assert prio.ranked("title", ["anilist", "jikan"]) == ["anilist", "jikan"]


# --- scalars --------------------------------------------------------------------------


def test_highest_priority_wins_and_gaps_are_filled() -> None:
    merged = merge_details(
        [
            d("jikan", description="from jikan", unit_count=12, average_score=80.0),
            d("anilist", description=None, unit_count=None, release_status=ReleaseStatus.FINISHED),
        ],
        PRIO,
    )
    assert merged.title == "anilist title"
    assert merged.description == "from jikan"  # anilist had none -> filled from jikan
    assert merged.unit_count == 12
    assert merged.release_status is ReleaseStatus.FINISHED
    assert merged.sources["description"] == "jikan"
    assert merged.sources["title"] == "anilist"


def test_field_override_changes_the_winner() -> None:
    sources = [d("anilist", description="A"), d("jikan", description="J")]
    assert merge_details(sources, PRIO).description == "A"
    prio = FieldPriorities(("anilist", "jikan"), {"description": ["jikan"]})
    assert merge_details(sources, prio).description == "J"


def test_empty_string_counts_as_missing() -> None:
    merged = merge_details([d("anilist", description=""), d("jikan", description="J")], PRIO)
    assert merged.description == "J"


def test_dates_come_as_a_consistent_pair() -> None:
    merged = merge_details(
        [
            d("anilist", start_date=date(2023, 9, 29), end_date=None),
            d("jikan", start_date=date(2023, 9, 30), end_date=date(2024, 3, 22)),
        ],
        PRIO,
    )
    assert (merged.start_date, merged.end_date) == (date(2023, 9, 29), None)


def test_end_date_alone_is_still_used() -> None:
    merged = merge_details([d("anilist"), d("jikan", end_date=date(2024, 1, 1))], PRIO)
    assert merged.start_date is None and merged.end_date == date(2024, 1, 1)


def test_season_and_year_stay_together() -> None:
    merged = merge_details(
        [d("anilist", season_year=2023, season="fall"), d("jikan", season_year=2022, season="x")],
        PRIO,
    )
    assert (merged.season, merged.season_year) == ("fall", 2023)


def test_adult_if_any_source_says_so() -> None:
    assert merge_details([d("anilist"), d("jikan", is_adult=True)], PRIO).is_adult is True
    assert merge_details([d("anilist"), d("jikan")], PRIO).is_adult is False


def test_format_and_score_and_country() -> None:
    merged = merge_details(
        [
            d("jikan", format=MediaFormat.TV, country_of_origin="JP", average_score=82.5),
            d("anilist", format=None, average_score=None),
        ],
        PRIO,
    )
    assert merged.format is MediaFormat.TV and merged.country_of_origin == "JP"
    assert merged.average_score == 82.5


# --- collections ----------------------------------------------------------------------


def test_titles_are_unioned_without_case_duplicates() -> None:
    merged = merge_details(
        [
            d(
                "anilist",
                title="Sousou no Frieren",
                titles=(TitleDTO(kind=TitleKind.ROMAJI, title="Sousou no Frieren"),),
            ),
            d(
                "jikan",
                titles=(
                    TitleDTO(kind=TitleKind.ROMAJI, title="sousou no frieren"),
                    TitleDTO(kind=TitleKind.ENGLISH, title="Frieren"),
                ),
            ),
        ],
        PRIO,
    )
    assert [(t.kind, t.title) for t in merged.titles][:2] == [
        (TitleKind.ROMAJI, "Sousou no Frieren"),
        (TitleKind.ENGLISH, "Frieren"),
    ]
    assert (
        len(
            [t for t in merged.titles if t.kind is TitleKind.ROMAJI and "sousou" in t.title.lower()]
        )
        == 1
    )


def test_display_title_is_always_among_titles() -> None:
    merged = merge_details([d("anilist", title="Only Title")], PRIO)
    assert [t.title for t in merged.titles] == ["Only Title"]


def test_genres_dedupe_case_insensitively_keeping_first_spelling() -> None:
    merged = merge_details(
        [d("anilist", genres=("Fantasy", "Drama")), d("jikan", genres=("fantasy", " Adventure "))],
        PRIO,
    )
    assert merged.genres == ["Fantasy", "Drama", "Adventure"]


def test_tags_merge_keeps_max_rank_and_flags() -> None:
    merged = merge_details(
        [
            d("anilist", tags=(TagDTO(name="Elf", rank=60),)),
            d("jikan", tags=(TagDTO(name="elf", rank=90, category="Cast", is_adult=True),)),
        ],
        PRIO,
    )
    (tag,) = merged.tags
    assert (tag.name, tag.rank, tag.category, tag.is_adult) == ("Elf", 90, "Cast", True)


def test_tag_rank_none_does_not_beat_a_number() -> None:
    merged = merge_details(
        [d("anilist", tags=(TagDTO(name="X"),)), d("jikan", tags=(TagDTO(name="x", rank=5),))], PRIO
    )
    assert merged.tags[0].rank == 5


def test_credits_dedupe_and_promote_main() -> None:
    merged = merge_details(
        [
            d(
                "anilist",
                credits=(
                    CreditDTO(name="Madhouse", kind=CreatorKind.COMPANY, role=CreditRole.STUDIO),
                ),
            ),
            d(
                "jikan",
                credits=(
                    CreditDTO(
                        name="MADHOUSE",
                        kind=CreatorKind.COMPANY,
                        role=CreditRole.STUDIO,
                        is_main=True,
                    ),
                    CreditDTO(name="Madhouse", kind=CreatorKind.COMPANY, role=CreditRole.PRODUCER),
                ),
            ),
        ],
        PRIO,
    )
    assert len(merged.credits) == 2
    studio = next(c for c in merged.credits if c.role is CreditRole.STUDIO)
    assert studio.is_main is True and studio.name == "Madhouse"


def test_images_dedupe_by_kind_and_url() -> None:
    img = ImageDTO(kind=ImageKind.COVER, url="https://x/a.jpg")
    merged = merge_details(
        [
            d("anilist", images=(img,)),
            d("jikan", images=(img, ImageDTO(kind=ImageKind.COVER, url="https://x/b.jpg"))),
        ],
        PRIO,
    )
    assert [i.url for i in merged.images] == ["https://x/a.jpg", "https://x/b.jpg"]


def test_relations_use_canonical_namespaces_and_dedupe() -> None:
    rel = RelationDTO(external_id="9", relation_type=RelationType.SEQUEL, title="S2")
    merged = merge_details([d("jikan", relations=(rel,)), d("anilist", relations=(rel,))], PRIO)
    assert {(r.namespace, r.external_id) for r in merged.relations} == {
        ("anilist", "9"),
        ("mal", "9"),
    }


# --- external ids ---------------------------------------------------------------------


def test_external_ids_own_beat_cross_refs_and_use_canonical_namespace() -> None:
    merged = merge_details(
        [
            d(
                "anilist",
                external_id="154587",
                cross_references={"mal": "WRONG", "anidb": "17617"},
                url="https://al/1",
            ),
            d("jikan", external_id="52991", cross_references={"mal": "52991"}),
        ],
        PRIO,
    )
    ids = {i.namespace: i for i in merged.external_ids}
    assert ids["anilist"].external_id == "154587" and ids["anilist"].authoritative
    assert ids["anilist"].url == "https://al/1"
    assert ids["mal"].external_id == "52991" and ids["mal"].authoritative  # jikan's own id
    assert ids["anidb"].external_id == "17617" and not ids["anidb"].authoritative


def test_cross_ref_priority_when_providers_disagree() -> None:
    merged = merge_details(
        [
            d("anilist", cross_references={"kitsu": "1"}),
            d("mangadex", cross_references={"kitsu": "2"}),
        ],
        PRIO,
    )
    assert {i.namespace: i.external_id for i in merged.external_ids}["kitsu"] == "1"


# --- validation -----------------------------------------------------------------------


def test_requires_sources() -> None:
    with pytest.raises(ValueError, match="at least one"):
        merge_details([], PRIO)


def test_rejects_mixed_media_types() -> None:
    with pytest.raises(ValueError, match="different media types"):
        merge_details([d("anilist"), d("jikan", media_type=MediaType.MANGA)], PRIO)


def test_rejects_duplicate_provider() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        merge_details([d("anilist"), d("anilist", external_id="2")], PRIO)


def test_single_source_roundtrips() -> None:
    merged = merge_details([d("anilist", genres=("A",), unit_count=3)], PRIO)
    assert (
        merged.genres == ["A"] and merged.unit_count == 3 and merged.media_type is MediaType.ANIME
    )


# --- units ----------------------------------------------------------------------------

T0 = datetime(2024, 1, 1, tzinfo=UTC)


def u(n: float, **kw: object) -> UnitInfo:
    return UnitInfo(kind=UnitKind.EPISODE, number=n, **kw)  # type: ignore[arg-type]


def test_units_combine_dates_and_titles_from_different_providers() -> None:
    merged = merge_units(
        {
            "anilist": [u(1, released_at=T0), u(2, released_at=T0 + timedelta(days=7))],
            "jikan": [u(1, title="The Journey's End", duration_minutes=24), u(2, title="Next")],
        },
        PRIO,
    )
    assert [(x.number, x.title, x.released_at) for x in merged] == [
        (1, "The Journey's End", T0),
        (2, "Next", T0 + timedelta(days=7)),
    ]
    assert merged[0].duration_minutes == 24


def test_units_higher_priority_value_wins_on_conflict() -> None:
    merged = merge_units(
        {"anilist": [u(1, title="A")], "jikan": [u(1, title="J")]},
        FieldPriorities(("anilist", "jikan"), {"units": ["jikan"]}),
    )
    assert merged[0].title == "J"


def test_units_union_of_numbers_sorted_by_season_then_number() -> None:
    merged = merge_units(
        {
            "anilist": [u(2), u(1, season_number=2)],
            "jikan": [u(1), u(2.5)],
        },
        PRIO,
    )
    assert [(x.season_number, x.number) for x in merged] == [(0, 1), (0, 2), (0, 2.5), (2, 1)]


def test_units_empty() -> None:
    assert merge_units({}, PRIO) == []
    assert merge_units({"anilist": []}, PRIO) == []


def test_chapters_and_episodes_with_same_number_are_distinct() -> None:
    merged = merge_units(
        {
            "x": [
                UnitInfo(kind=UnitKind.CHAPTER, number=1),
                UnitInfo(kind=UnitKind.EPISODE, number=1),
            ]
        },
        PRIO,
    )
    assert len(merged) == 2


# --- refresh policy -------------------------------------------------------------------

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


def test_never_refreshed_is_stale() -> None:
    assert RefreshPolicy().is_stale(RefreshKind.METADATA, ReleaseStatus.FINISHED, None, NOW)


@pytest.mark.parametrize(
    ("status", "age_hours", "stale"),
    [
        (ReleaseStatus.RELEASING, 5, False),
        (ReleaseStatus.RELEASING, 7, True),
        (ReleaseStatus.FINISHED, 24 * 29, False),
        (ReleaseStatus.FINISHED, 24 * 31, True),
        (ReleaseStatus.NOT_YET_RELEASED, 25, True),
        (None, 7, True),  # unknown status behaves like RELEASING
    ],
)
def test_metadata_ttl_depends_on_status(
    status: ReleaseStatus | None, age_hours: float, stale: bool
) -> None:
    refreshed = NOW - timedelta(hours=age_hours)
    assert RefreshPolicy().is_stale(RefreshKind.METADATA, status, refreshed, NOW) is stale


def test_units_go_stale_faster_than_metadata_while_releasing() -> None:
    refreshed = NOW - timedelta(hours=2)
    policy = RefreshPolicy()
    assert policy.is_stale(RefreshKind.UNITS, ReleaseStatus.RELEASING, refreshed, NOW)
    assert not policy.is_stale(RefreshKind.METADATA, ReleaseStatus.RELEASING, refreshed, NOW)


def test_ttl_overrides_from_settings() -> None:
    policy = RefreshPolicy.from_settings(
        AggregationSettings(metadata_ttl_hours={"releasing": 1}, units_ttl_hours={"finished": 2})
    )
    assert policy.ttl(RefreshKind.METADATA, ReleaseStatus.RELEASING) == timedelta(hours=1)
    assert policy.ttl(RefreshKind.UNITS, ReleaseStatus.FINISHED) == timedelta(hours=2)
    assert policy.ttl(RefreshKind.METADATA, ReleaseStatus.FINISHED) == timedelta(
        days=30
    )  # default kept


def test_unknown_status_in_settings_is_a_clear_error() -> None:
    with pytest.raises(ValueError, match="unknown release status 'bogus'"):
        RefreshPolicy.from_settings(AggregationSettings(metadata_ttl_hours={"bogus": 1}))


def test_is_stale_defaults_now_to_current_time() -> None:
    assert not RefreshPolicy().is_stale(
        RefreshKind.METADATA, ReleaseStatus.FINISHED, datetime.now(UTC)
    )


def test_book_fields_come_from_the_best_provider_that_has_them() -> None:
    book = {"media_type": MediaType.BOOK}
    merged = merge_details(
        [
            d("openlibrary", subtitle="A subtitle", publisher="Ace", language="en", **book),
            d("googlebooks", publisher="Other", edition="2nd ed.", **book),
        ],
        FieldPriorities(default=("openlibrary", "googlebooks")),
    )
    assert (merged.subtitle, merged.publisher, merged.language, merged.edition) == (
        "A subtitle",
        "Ace",
        "en",
        "2nd ed.",
    )
