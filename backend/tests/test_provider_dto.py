"""DTO validation: providers must not be able to emit malformed data."""

import pytest
from pydantic import ValidationError

from lumtracker.models.enums import MediaType, UnitKind
from lumtracker.providers import MediaDetails, SearchResult, TagDTO, UnitInfo


def details(**kw: object) -> MediaDetails:
    return MediaDetails(
        provider="x",
        external_id="1",
        media_type=MediaType.ANIME,
        title="T",
        **kw,  # type: ignore[arg-type]
    )


def test_dtos_are_immutable() -> None:
    d = details()
    with pytest.raises(ValidationError):
        d.title = "other"


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        SearchResult(provider="x", external_id="1", media_type=MediaType.ANIME, title="t", bogus=1)  # type: ignore[call-arg]


@pytest.mark.parametrize("score", [-1, 101])
def test_average_score_must_be_normalised(score: float) -> None:
    with pytest.raises(ValidationError):
        details(average_score=score)


def test_empty_title_rejected() -> None:
    with pytest.raises(ValidationError):
        SearchResult(provider="x", external_id="1", media_type=MediaType.ANIME, title="")


def test_tag_rank_and_unit_number_bounds() -> None:
    with pytest.raises(ValidationError):
        TagDTO(name="t", rank=101)
    with pytest.raises(ValidationError):
        UnitInfo(kind=UnitKind.EPISODE, number=-1)


def test_defaults_are_independent_per_instance() -> None:
    a, b = details(), details()
    assert a.cross_references is not b.cross_references
