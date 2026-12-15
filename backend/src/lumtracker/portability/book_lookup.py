"""Find the provider work of a book from a Goodreads/StoryGraph row (network: provider searches).

Order: the ISBN-13, then the ISBN-10, each searched at every enabled book provider (Open
Library, then Google Books); then a title search whose hits must have the same title (case,
punctuation and subtitles ignored) and, when the provider reports credits, one of the file's
authors by surname. The first hit becomes a provider reference on the item
(``ExternalRef("openlibrary", "OL...W")``), which the normal fetch path then materialises.
Nothing is written here.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence

from lumtracker.models import MediaType
from lumtracker.portability.schemas import ExternalRef, ImportItem
from lumtracker.providers import MetadataProvider, ProviderError, ProviderRegistry

logger = logging.getLogger(__name__)

#: Book providers searched, in preference order.
BOOK_PROVIDERS = ("openlibrary", "googlebooks")
_TITLE_LIMIT = 5


def _enabled_book_providers(registry: ProviderRegistry) -> list[MetadataProvider]:
    found: list[MetadataProvider] = []
    for name in BOOK_PROVIDERS:
        if registry.is_enabled(name):
            provider = registry.get(name)
            if provider.supports(MediaType.BOOK):
                found.append(provider)
    return found


def _without_series(title: str) -> str:
    """The title without a parenthesised part, such as the series of a Goodreads title."""
    return " ".join(re.sub(r"\([^)]*\)", " ", title).split())


def _core_title(title: str) -> str:
    """Comparable form of a title: no series part, no subtitle after a colon, no punctuation."""
    text = _without_series(title).split(":", 1)[0]
    return " ".join(re.sub(r"[^\w]+", " ", text.lower()).split())


def _surname(name: str) -> str:
    words = re.sub(r"[^\w\s]+", " ", name.lower()).split()
    return words[-1] if words else ""


async def lookup_book(registry: ProviderRegistry, item: ImportItem) -> None:
    """Search the book providers for ``item``; on a hit append its provider reference.

    On no hit ``item.lookup_reason`` says why. Provider failures are not raised: they are
    recorded in the reason, so the item ends up unmatched and the import continues.
    Clears ``needs_lookup`` so the lookup runs once per item.
    """
    item.needs_lookup = False
    providers = _enabled_book_providers(registry)
    if not providers:
        item.lookup_reason = "no book provider is enabled (Open Library or Google Books)"
        return
    failures: list[str] = []
    hit = await _by_isbn(providers, item, failures)
    if hit is None:
        hit = await _by_title(providers, item, failures)
    if hit is not None:
        item.refs = (*item.refs, ExternalRef(*hit))
        return
    reason = "not found by ISBN or by title and author at " + ", ".join(
        p.display_name for p in providers
    )
    if failures:
        reason += f" (provider errors: {'; '.join(sorted(set(failures)))})"
    item.lookup_reason = reason


async def _by_isbn(
    providers: Sequence[MetadataProvider], item: ImportItem, failures: list[str]
) -> tuple[str, str] | None:
    for kind in ("isbn13", "isbn10"):
        for ref in item.refs:
            if ref.provider != kind:
                continue
            for provider in providers:
                try:
                    results = await provider.search(ref.external_id, MediaType.BOOK, limit=1)
                except (ProviderError, TimeoutError) as exc:
                    failures.append(f"{provider.name}: {exc.__class__.__name__}")
                    continue
                if results:
                    return provider.name, results[0].external_id
    return None


async def _by_title(
    providers: Sequence[MetadataProvider], item: ImportItem, failures: list[str]
) -> tuple[str, str] | None:
    wanted = _core_title(item.title)
    if not wanted:
        return None
    base = _without_series(item.title)
    query = f"{base} {item.authors[0]}" if item.authors else base
    surnames = {_surname(a) for a in item.authors} - {""}
    for provider in providers:
        try:
            results = await provider.search(query, MediaType.BOOK, limit=_TITLE_LIMIT)
            for result in results:
                if _core_title(result.title) != wanted:
                    continue
                if not surnames:
                    return provider.name, result.external_id
                details = await provider.get(result.external_id, MediaType.BOOK)
                credited = {_surname(c.name) for c in details.credits}
                if not credited or credited & surnames:
                    return provider.name, result.external_id
        except (ProviderError, TimeoutError) as exc:
            failures.append(f"{provider.name}: {exc.__class__.__name__}")
    return None
