"""Pure helpers for deciding whether records from different providers are the same work.

Cross-references (e.g. AniList's ``idMal``) are the reliable signal and are handled
elsewhere. These helpers cover the fuzzy fallback: titles, year and format. Titles in
different languages ("Attack on Titan" vs "Shingeki no Kyojin") are deliberately NOT
expected to match here; that is what cross-references are for.

Everything in this module is pure: no I/O and no third-party dependencies.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from difflib import SequenceMatcher

from lumtracker.models.enums import MediaFormat, MediaType
from lumtracker.providers.dto import SearchResult

_NAMESPACE_ALIASES = {"jikan": "mal"}

#: Trailing qualifiers that only describe the medium or a disambiguating year, never the
#: work itself. Deliberately conservative: "season 2", "part 2", "the movie", "the
#: animation" etc. distinguish different works and are kept.
_TRAILING_NOISE = re.compile(r"\s*\((?:tv|manga|anime|novel|light novel|\d{4})\)\s*$")
_LEADING_ARTICLE = re.compile(r"^(?:the|a|an)\s+")
_ORDINAL = re.compile(r"^(\d+)(?:st|nd|rd|th)$")
_ROMAN = {"ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9}
_APOSTROPHES = "'’‘`"
_NUMERIC_MISMATCH_CAP = 0.6

_FORMAT_FAMILIES: tuple[frozenset[MediaFormat], ...] = (
    frozenset({MediaFormat.TV, MediaFormat.TV_SHORT, MediaFormat.ONA}),
    frozenset({MediaFormat.OVA, MediaFormat.SPECIAL}),
    frozenset({MediaFormat.MOVIE}),
    frozenset({MediaFormat.MANGA, MediaFormat.MANHWA, MediaFormat.MANHUA, MediaFormat.WEBTOON}),
    frozenset({MediaFormat.NOVEL}),
    frozenset({MediaFormat.ONE_SHOT}),
)


def canonical_namespace(provider: str) -> str:
    """Map a provider name to the namespace its ids live in (``jikan`` -> ``mal``)."""
    name = provider.strip().lower()
    return _NAMESPACE_ALIASES.get(name, name)


def _is_cjk(ch: str) -> bool:
    """True for kana, hangul and CJK ideographs, whose combining marks are significant."""
    cp = ord(ch)
    if cp in (0x30A0, 0x30FB):  # kana-block punctuation: double hyphen, middle dot
        return False
    return (
        0x3040 <= cp <= 0x30FF  # hiragana + katakana
        or 0x3400 <= cp <= 0x4DBF
        or 0x4E00 <= cp <= 0x9FFF
        or 0xF900 <= cp <= 0xFAFF
        or 0xAC00 <= cp <= 0xD7AF  # hangul syllables
        or 0x1100 <= cp <= 0x11FF
        or 0xFF66 <= cp <= 0xFF9F  # halfwidth katakana (normally folded by NFKC)
    )


def normalize_title(title: str) -> str:
    """Normalize a title for comparison.

    Casefolds, applies NFKC, strips diacritics from non-CJK characters (CJK text is kept
    intact, voiced-sound marks included), turns punctuation/symbols into spaces (apostrophes
    are dropped), collapses whitespace and drops a leading "the/a/an".

    Only trailing ``(tv)``, ``(manga)``, ``(anime)``, ``(novel)``, ``(light novel)`` and a
    trailing ``(YYYY)`` are removed. Season/part markers ("Season 2", "Part 2", "S2"),
    "The Animation" and "The Movie" are kept because they distinguish different works.
    """
    text = unicodedata.normalize("NFKC", title).casefold().strip()
    previous = None
    while previous != text:
        previous = text
        text = _TRAILING_NOISE.sub("", text)
    out: list[str] = []
    for ch in text:
        if ch in _APOSTROPHES:
            continue
        if _is_cjk(ch):
            out.append(ch)
            continue
        for part in unicodedata.normalize("NFKD", ch):
            category = unicodedata.category(part)
            if category == "Mn":
                continue
            if category[0] in "PSZC":
                out.append(" ")
            else:
                out.append(part)
    collapsed = " ".join("".join(out).split())
    return _LEADING_ARTICLE.sub("", collapsed)


def _numbers(tokens: Iterable[str]) -> list[int]:
    """Sorted numeric markers: digits, ordinals ("2nd") and roman numerals II-IX."""
    found: list[int] = []
    for token in tokens:
        if token.isascii() and token.isdigit():
            found.append(int(token))
        elif (m := _ORDINAL.match(token)) is not None:
            found.append(int(m.group(1)))
        elif token in _ROMAN:
            found.append(_ROMAN[token])
    return sorted(found)


def title_similarity(a: str, b: str) -> float:
    """Similarity in ``[0, 1]`` between two titles.

    Uses the max of a character-level ratio and a word-order-insensitive ratio over the
    normalized forms. If the titles carry different numeric markers (``Season 2`` vs
    ``Season 3``, ``100`` vs ``100 II``) the score is capped at 0.6 so sequels are never
    auto-merged. Empty (after normalization) input scores 0.0.
    """
    na, nb = normalize_title(a), normalize_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = na.split(), nb.split()
    direct = SequenceMatcher(None, na, nb).ratio()
    reordered = SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio()
    score = max(direct, reordered)
    if _numbers(ta) != _numbers(tb):
        score = min(score, _NUMERIC_MISMATCH_CAP)
    return score


def best_title_similarity(a: Iterable[str], b: Iterable[str]) -> float:
    """Highest pairwise :func:`title_similarity`; 0.0 when either side is empty."""
    right = list(b)
    return max((title_similarity(x, y) for x in a for y in right), default=0.0)


def years_compatible(a: int | None, b: int | None, tolerance: int = 1) -> bool:
    """True when either year is unknown or they differ by at most ``tolerance``."""
    return a is None or b is None or abs(a - b) <= tolerance


def formats_compatible(a: MediaFormat | None, b: MediaFormat | None) -> bool:
    """True when formats are unknown/OTHER, equal, or in the same family.

    Families: ``{TV, TV_SHORT, ONA}``, ``{OVA, SPECIAL}``, ``{MOVIE}``,
    ``{MANGA, MANHWA, MANHUA, WEBTOON}``, ``{NOVEL}``, ``{ONE_SHOT}``. MOVIE is kept apart
    from TV because providers rarely disagree on that and a film is a different work from
    its series. MUSIC belongs to no family and so only matches itself.
    """
    if a is None or b is None or a == MediaFormat.OTHER or b == MediaFormat.OTHER:
        return True
    if a == b:
        return True
    return any(a in family and b in family for family in _FORMAT_FAMILIES)


def is_plausible_match(
    a_titles: Iterable[str],
    b_titles: Iterable[str],
    *,
    a_year: int | None = None,
    b_year: int | None = None,
    a_format: MediaFormat | None = None,
    b_format: MediaFormat | None = None,
    threshold: float = 0.88,
) -> bool:
    """True when years and formats are compatible and the best title score >= threshold."""
    if not years_compatible(a_year, b_year) or not formats_compatible(a_format, b_format):
        return False
    return best_title_similarity(a_titles, b_titles) >= threshold


# --- books -----------------------------------------------------------------------------
#
# A book is one *work*: its editions (paperback, reprint, translation) share the title and
# author and differ in ISBN, page count and publisher. Two hits are the same book when they
# share an ISBN (in either form), or when the authors agree and the titles are the same up to
# the normal title rules. Years are ignored: Open Library dates the first publication, Google
# Books the edition. Different volumes stay apart because numeric and sequel markers cap the
# title score ("Dune" vs "Dune Messiah" is well below the threshold).

_ISBN_SHAPE = re.compile(r"^(?:\d{9}[\dX]|\d{13})$")
_ISBN_LABEL = re.compile(r"^isbn[-: ]*(?:1[03][-: ]*)?", re.IGNORECASE)
_AUTHOR_THRESHOLD = 0.8


def normalize_isbn(value: str) -> str | None:
    """The bare ISBN (digits, final ``X`` upper-cased) in ``value``, or ``None`` if not one.

    Accepts hyphens, spaces and an ``ISBN`` label. Only the shape is checked here; use
    :func:`isbn13_of` to also verify the check digit.
    """
    text = _ISBN_LABEL.sub("", value.strip())
    text = re.sub(r"[\s-]+", "", text).upper()
    return text if _ISBN_SHAPE.match(text) else None


def _isbn13_check(twelve: str) -> str:
    total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(twelve))
    return str((10 - total % 10) % 10)


def _isbn10_check(nine: str) -> str:
    check = (11 - sum((10 - i) * int(c) for i, c in enumerate(nine)) % 11) % 11
    return "X" if check == 10 else str(check)


def isbn13_of(value: str) -> str | None:
    """The ISBN-13 form of a valid ISBN-10 or ISBN-13; ``None`` for anything else.

    Both forms of one edition map to the same ISBN-13, which is how an ISBN-10 from one
    provider and an ISBN-13 from another are recognised as the same book.
    """
    isbn = normalize_isbn(value)
    if isbn is None:
        return None
    if len(isbn) == 10:
        if isbn[9] != _isbn10_check(isbn[:9]):
            return None
        core = "978" + isbn[:9]
        return core + _isbn13_check(core)
    return isbn if isbn[12] == _isbn13_check(isbn[:12]) else None


def book_isbn_keys(isbns: Iterable[str]) -> set[str]:
    """ISBNs as comparable ISBN-13 strings; invalid numbers are ignored."""
    return {k for k in (isbn13_of(i) for i in isbns) if k}


def author_key(name: str) -> str:
    """Order-insensitive form of a person name (``"Herbert, Frank"`` equals ``"Frank Herbert"``)."""
    return " ".join(sorted(normalize_title(name).split()))


def authors_compatible(a: Sequence[str], b: Sequence[str]) -> bool:
    """True when either list is empty, they share an author, or the first authors are alike.

    A missing author list never counts against a match; a different first author does
    (same title, different author is a different book).
    """
    if not a or not b:
        return True
    keys_a = [author_key(x) for x in a]
    keys_b = [author_key(x) for x in b]
    if set(keys_a) & set(keys_b):
        return True
    return SequenceMatcher(None, keys_a[0], keys_b[0]).ratio() >= _AUTHOR_THRESHOLD


def same_book(
    a_titles: Sequence[str],
    a_authors: Sequence[str],
    a_isbns: Iterable[str],
    b_titles: Sequence[str],
    b_authors: Sequence[str],
    b_isbns: Iterable[str],
    *,
    threshold: float = 0.88,
) -> bool:
    """Whether two descriptions are the same book (one work, any edition).

    A shared ISBN is decisive. Otherwise the authors must be compatible and the best title
    similarity must reach ``threshold``.
    """
    if book_isbn_keys(a_isbns) & book_isbn_keys(b_isbns):
        return True
    if not authors_compatible(a_authors, b_authors):
        return False
    return best_title_similarity(a_titles, b_titles) >= threshold


def books_match(a: SearchResult, b: SearchResult, *, threshold: float = 0.88) -> bool:
    """:func:`same_book` for two search hits."""
    return same_book(
        [a.title], a.authors, a.isbns, [b.title], b.authors, b.isbns, threshold=threshold
    )


def prepare_book_hits(query: str, hits: Sequence[SearchResult]) -> list[SearchResult]:
    """Make one provider's answer to an ISBN query point at exactly one book.

    An ISBN identifies one edition, so when ``query`` is a valid ISBN a provider's book hits
    are tagged with that ISBN (the provider answered *for* it, even if its hit does not list
    it) and only its first book hit is kept: several hits for one ISBN are the same book.
    Other queries, and non-book hits, are returned unchanged.
    """
    isbn = normalize_isbn(query)
    if isbn is None or isbn13_of(isbn) is None:
        return list(hits)
    out: list[SearchResult] = []
    for hit in hits:
        if hit.media_type is not MediaType.BOOK:
            out.append(hit)
            continue
        if any(o.media_type is MediaType.BOOK and o.provider == hit.provider for o in out):
            continue  # one book per provider for an ISBN
        if isbn not in hit.isbns:
            hit = hit.model_copy(update={"isbns": (*hit.isbns, isbn)})
        out.append(hit)
    return out


def _all_titles(hit: SearchResult) -> list[str]:
    """The hit's main title plus its alternate titles, without duplicates."""
    return list(dict.fromkeys([hit.title, *(t.title for t in hit.titles)]))


def _refs(hit: SearchResult) -> set[tuple[str, str]]:
    """The hit's own id and cross references as ``(namespace, id)`` pairs."""
    refs = {(canonical_namespace(hit.provider), hit.external_id)}
    refs.update((canonical_namespace(ns), str(v)) for ns, v in hit.cross_references.items())
    return refs


def _shares_reference(a: SearchResult, b: SearchResult) -> bool:
    """True when both hits carry the same id in one namespace (e.g. AniList's ``idMal``)."""
    return a.media_type is b.media_type and bool(_refs(a) & _refs(b))


def _same_hit(a: SearchResult, b: SearchResult, threshold: float) -> bool:
    """Books use ISBN and author rules; every other media type the title/year/format rules."""
    if a.media_type is MediaType.BOOK and b.media_type is MediaType.BOOK:
        return books_match(a, b, threshold=threshold)
    if _shares_reference(a, b):
        return True
    return is_plausible_match(
        _all_titles(a),
        _all_titles(b),
        a_year=a.year,
        b_year=b.year,
        a_format=a.format,
        b_format=b.format,
        threshold=threshold,
    )


def group_search_results(
    results: Sequence[SearchResult], *, threshold: float = 0.88
) -> list[list[SearchResult]]:
    """Group results that describe the same work across providers.

    Greedy single pass in input order (order the input to set provider priority). A result
    joins the first group that has no member from its provider and contains a plausible
    match; otherwise it starts a new group. Results from one provider are never merged, so
    each group holds at most one result per provider. Groups are ordered by first member
    and members keep input order. Deterministic.
    """
    groups: list[list[SearchResult]] = []
    for result in results:
        for group in groups:
            if any(m.provider == result.provider for m in group):
                continue
            if any(_same_hit(m, result, threshold) for m in group):
                group.append(result)
                break
        else:
            groups.append([result])
    return groups
