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

from lumtracker.models.enums import MediaFormat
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
            if any(
                is_plausible_match(
                    [m.title],
                    [result.title],
                    a_year=m.year,
                    b_year=result.year,
                    a_format=m.format,
                    b_format=result.format,
                    threshold=threshold,
                )
                for m in group
            ):
                group.append(result)
                break
        else:
            groups.append([result])
    return groups
