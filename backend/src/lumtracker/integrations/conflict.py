"""Conflict resolution between a LumTracker entry and the same item on a remote system.

Connectors call :func:`resolve_conflict` (or ``ctx.resolve``) for every item that exists on
both sides, then write whatever :attr:`Resolution.state` says to the loser's side.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import NamedTuple

from lumtracker.models.enums import LibraryStatus
from lumtracker.models.integrations import ConflictPolicy


class ItemState(NamedTuple):
    """The comparable part of a library item, on either side.

    ``score`` uses LumTracker's 0-100 scale; ``updated_at`` is when that side last changed
    the item (``None`` when the remote cannot say). Use ``None`` for values a side does not
    track; they never count as a difference on their own (see :func:`differs`).
    """

    status: LibraryStatus | None
    progress: int | None
    score: int | None
    updated_at: datetime | None


class Winner(StrEnum):
    """Which side's values should be kept."""

    NONE = "none"  # nothing to do: no difference
    LOCAL = "local"  # LumTracker's values win; push them to the remote
    REMOTE = "remote"  # the remote's values win; apply them in LumTracker


@dataclass(frozen=True, slots=True)
class Resolution:
    """Outcome of :func:`resolve_conflict`."""

    winner: Winner
    #: The values to keep (the winner's). ``None`` only when both sides are ``None``.
    state: ItemState | None
    #: True when both sides existed and genuinely disagreed (so a policy had to decide).
    conflict: bool


def differs(local: ItemState, remote: ItemState) -> bool:
    """Whether the two sides disagree on status, progress or score.

    A field that one side does not track (``None``) is not a disagreement. ``updated_at`` is
    never compared here: equal data with different timestamps is not a conflict.
    """
    for a, b in (
        (local.status, remote.status),
        (local.progress, remote.progress),
        (local.score, remote.score),
    ):
        if a is not None and b is not None and a != b:
            return True
    return False


def resolve_conflict(
    local: ItemState | None, remote: ItemState | None, policy: ConflictPolicy
) -> Resolution:
    """Decide which side's values to keep.

    =================  ==============================================================
    situation          result
    =================  ==============================================================
    only one side      that side wins (no conflict): the other is created from it
    sides agree        ``Winner.NONE``
    ``lumtracker_wins``  local
    ``remote_wins``      remote
    ``newest_wins``      the side with the later ``updated_at``; a side without a
                         timestamp loses to one with it; a tie or no timestamps at all
                         goes to LumTracker (the conservative choice)
    =================  ==============================================================

    The whole ``(status, progress, score)`` tuple moves together: fields are never mixed
    from both sides, so the result is always a state one side actually had.
    """
    if local is None and remote is None:
        return Resolution(Winner.NONE, None, False)
    if remote is None:
        return Resolution(Winner.LOCAL, local, False)
    if local is None:
        return Resolution(Winner.REMOTE, remote, False)
    if not differs(local, remote):
        return Resolution(Winner.NONE, local, False)
    if policy is ConflictPolicy.REMOTE_WINS:
        winner = Winner.REMOTE
    elif policy is ConflictPolicy.NEWEST_WINS:
        winner = _newest(local, remote)
    else:
        winner = Winner.LOCAL
    return Resolution(winner, remote if winner is Winner.REMOTE else local, True)


def _newest(local: ItemState, remote: ItemState) -> Winner:
    lt, rt = local.updated_at, remote.updated_at
    if rt is not None and (lt is None or rt > lt):
        return Winner.REMOTE
    return Winner.LOCAL
