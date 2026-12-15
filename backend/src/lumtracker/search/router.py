"""``GET /api/search``."""

from __future__ import annotations

from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import MediaFormat, MediaType, User
from lumtracker.modules import ModuleScope, narrow
from lumtracker.preferences.deps import TitlePreference
from lumtracker.preferences.service import localized_titles
from lumtracker.search.service import ProviderReport, ProviderStatus, SearchItem, SearchService
from lumtracker.sources.service import disabled_providers
from lumtracker.titles import TitleLanguage

router = APIRouter(prefix="/api/search", tags=["search"])


class SourceOut(BaseModel):
    """One provider's view of a result."""

    provider: str
    external_id: str
    title: str
    url: str | None


class ResultOut(BaseModel):
    """A de-duplicated search result."""

    media_type: MediaType
    #: The title to show: the caller's ``title_language`` applied, using the alternate titles
    #: the providers returned (or the stored ones when the work is already known).
    title: str
    #: The primary source's own title, whatever the preference.
    original_title: str
    format: MediaFormat | None
    year: int | None
    cover_url: str | None
    description: str | None
    sources: list[SourceOut]
    #: Local media id when LumTracker already has this work; otherwise null.
    media_id: int | None
    in_library: bool
    library_entry_id: int | None
    #: Author names of the first source that names any (books); empty otherwise.
    authors: list[str] = Field(default_factory=list)

    @classmethod
    def of(cls, item: SearchItem, language: TitleLanguage, known: str | None = None) -> Self:
        """``known``: the stored work's title in ``language``; it wins over provider alternates."""
        primary = item.primary

        # Fill gaps (cover, description, year) from lower-priority sources.
        def first[T](values: list[T | None]) -> T | None:
            return next((v for v in values if v), None)

        return cls(
            media_type=item.media_type,
            title=known or item.display_title(language),
            original_title=primary.title,
            format=first([s.format for s in item.sources]),
            year=first([s.year for s in item.sources]),
            cover_url=first([s.cover_url for s in item.sources]),
            description=first([s.description for s in item.sources]),
            sources=[
                SourceOut(provider=s.provider, external_id=s.external_id, title=s.title, url=s.url)
                for s in item.sources
            ],
            media_id=item.media_id,
            in_library=item.in_library,
            library_entry_id=item.library_entry_id,
            authors=list(next((list(s.authors) for s in item.sources if s.authors), [])),
        )


async def results_out(
    session: AsyncSession, items: list[SearchItem], language: TitleLanguage
) -> list[ResultOut]:
    """Render items for the API; works LumTracker already stores use their stored titles.

    That keeps a result identical to the same work in the library, whichever provider's
    alternates happened to be returned.
    """
    known = await localized_titles(
        session, [i.media_id for i in items if i.media_id is not None], language
    )
    return [
        ResultOut.of(i, language, known.get(i.media_id) if i.media_id is not None else None)
        for i in items
    ]


class ProviderOut(BaseModel):
    """How one provider fared."""

    provider: str
    display_name: str
    status: ProviderStatus
    count: int
    error: str | None

    @classmethod
    def of(cls, r: ProviderReport) -> Self:
        return cls(
            provider=r.provider,
            display_name=r.display_name,
            status=r.status,
            count=r.count,
            error=r.error,
        )


class SearchOut(BaseModel):
    """Search response: results plus per-provider status."""

    query: str
    results: list[ResultOut]
    providers: list[ProviderOut]
    #: Explains an empty result that is not an error (every source turned off); else null.
    message: str | None = None


@router.get("", response_model=SearchOut)
async def search(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    language: TitlePreference,
    scope: ModuleScope,
    q: Annotated[str, Query(min_length=1, max_length=200, description="Free-text query")],
    type: Annotated[MediaType | None, Query(description="Restrict to one media type")] = None,  # noqa: A002
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    providers: Annotated[
        str | None,
        Query(description="Comma-separated provider names to restrict this request to"),
    ] = None,
) -> SearchOut:
    """Search the user's enabled providers in parallel; one failing provider never fails it.

    Providers the user turned off (Settings, Sources) are skipped and listed with status
    ``disabled``. ``providers`` narrows a single request further (unknown names: 422); it
    can never re-enable a source the user turned off. ``module`` restricts the search to that
    module's media types; a ``type`` outside it gives no results (and no provider is asked).
    """
    if not q.strip():
        raise HTTPException(status_code=422, detail="Query must not be blank")
    registry = request.app.state.providers
    only: frozenset[str] | None = None
    if providers is not None:
        only = frozenset(n.strip().lower() for n in providers.split(",") if n.strip())
        unknown = sorted(only - set(registry.names()))
        if unknown or not only:
            raise HTTPException(422, f"Unknown providers: {', '.join(unknown) or '(none given)'}")
    service = SearchService(registry, request.app.state.settings.aggregation)
    report = await service.search(
        session,
        user.id,
        q.strip(),
        narrow(scope, type),
        limit=limit,
        disabled=await disabled_providers(session, user.id),
        only=only,
    )
    return SearchOut(
        query=q.strip(),
        results=await results_out(session, report.items, language),
        providers=[ProviderOut.of(p) for p in report.providers],
        message=report.message,
    )
