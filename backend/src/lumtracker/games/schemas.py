"""Request and response bodies of the Games API (``/api/games``)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NAME = Annotated[str, Field(min_length=1, max_length=256, description="Name; not blank.")]
#: Kind of a game: board game, computer or console game (video), browser game (web), other.
GameKind = Literal["board", "video", "web", "other"]


def _strip(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- games -------------------------------------------------------------------------------


class GameFields(_Body):
    year: int | None = Field(default=None, ge=1, le=3000)
    image_url: str | None = Field(default=None, max_length=1024)
    min_players: int | None = Field(default=None, ge=1, le=1000)
    max_players: int | None = Field(default=None, ge=1, le=1000)
    playing_time_minutes: int | None = Field(default=None, ge=1, le=100_000)
    weight: float | None = Field(default=None, ge=1, le=5, description="Complexity, 1 to 5.")
    designers: list[str] = Field(default_factory=list, max_length=100)
    categories: list[str] = Field(default_factory=list, max_length=100)
    notes: str | None = Field(default=None, max_length=10_000)


def _check_players(min_players: int | None, max_players: int | None) -> None:
    if min_players is not None and max_players is not None and min_players > max_players:
        raise ValueError("min_players cannot be greater than max_players")


class GameCreate(GameFields):
    """A game added by hand (``source = manual``)."""

    name: NAME
    kind: GameKind = Field(default="board", description="board, video, web or other.")

    _name = field_validator("name")(_strip)

    @model_validator(mode="after")
    def _players(self) -> GameCreate:
        _check_players(self.min_players, self.max_players)
        return self


class GameUpdate(_Body):
    """Fields to change; omitted fields stay as they are, ``null`` clears an optional field."""

    name: NAME | None = None
    kind: GameKind | None = None
    year: int | None = Field(default=None, ge=1, le=3000)
    image_url: str | None = Field(default=None, max_length=1024)
    min_players: int | None = Field(default=None, ge=1, le=1000)
    max_players: int | None = Field(default=None, ge=1, le=1000)
    playing_time_minutes: int | None = Field(default=None, ge=1, le=100_000)
    weight: float | None = Field(default=None, ge=1, le=5)
    designers: list[str] | None = Field(default=None, max_length=100)
    categories: list[str] | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=10_000)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("name cannot be null")
        return _strip(value)

    @field_validator("kind")
    @classmethod
    def _kind(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("kind cannot be null")
        return value

    @field_validator("designers", "categories")
    @classmethod
    def _lists(cls, value: list[str] | None) -> list[str]:
        if value is None:
            raise ValueError("cannot be null; send an empty list to clear")
        return value


class BggAdd(_Body):
    bgg_id: int = Field(ge=1, description="BoardGameGeek id of the game.")


class GameOut(BaseModel):
    id: int
    name: str
    year: int | None
    image_url: str | None
    bgg_id: int | None
    #: Steam app id of a game added from the Steam store; the store page is
    #: ``https://store.steampowered.com/app/<id>/``.
    steam_app_id: int | None
    min_players: int | None
    max_players: int | None
    playing_time_minutes: int | None
    weight: float | None
    designers: list[str]
    categories: list[str]
    source: str
    #: ``board``, ``video``, ``web`` or ``other``.
    kind: GameKind
    notes: str | None
    archived: bool
    created_at: datetime
    updated_at: datetime
    #: Logged plays of this game.
    play_count: int
    #: When it was last played (newest play), ``null`` if never.
    last_played_at: datetime | None
    #: Plays of this game in which the "me" player took part.
    my_play_count: int
    #: Plays of this game that the "me" player won.
    my_wins: int


class GamePage(BaseModel):
    items: list[GameOut]
    total: int
    limit: int
    offset: int


class BggSearchHit(BaseModel):
    bgg_id: int
    name: str
    year: int | None
    is_expansion: bool
    #: Already one of the user's games (``game_id`` says which).
    already_added: bool
    game_id: int | None


class BggSearchOut(BaseModel):
    items: list[BggSearchHit]


class SteamAdd(_Body):
    app_id: int = Field(ge=1, description="Steam app id of a computer game.")


class SteamSearchHit(BaseModel):
    app_id: int
    name: str
    #: Already one of the user's games (``game_id`` says which).
    already_added: bool
    game_id: int | None


class SteamSearchOut(BaseModel):
    items: list[SteamSearchHit]


# --- players -----------------------------------------------------------------------------


class PlayerCreate(_Body):
    name: Annotated[str, Field(min_length=1, max_length=128)]
    colour: str | None = Field(default=None, max_length=32)
    group_id: int | None = Field(default=None, description="A play group of yours, or none.")

    _name = field_validator("name")(_strip)


class PlayerUpdate(_Body):
    """Fields to change. ``group_id``: a group of yours, or ``null`` to clear the tag."""

    name: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    colour: str | None = Field(default=None, max_length=32)
    archived: bool | None = None
    group_id: int | None = Field(default=None, description="A play group of yours, or none.")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("name cannot be null")
        return _strip(value)

    @field_validator("archived")
    @classmethod
    def _archived(cls, value: bool | None) -> bool:
        if value is None:
            raise ValueError("archived cannot be null")
        return value


class PlayerMerge(_Body):
    into_id: int = Field(description="The player that keeps the results; this one is deleted.")


class PlayerOut(BaseModel):
    id: int
    name: str
    colour: str | None
    archived: bool
    #: The application user's own player (fixed: cannot be deleted, archived or merged away).
    is_me: bool
    created_at: datetime
    #: Plays this player took part in.
    play_count: int
    #: The player's group tag, or ``null`` when untagged.
    group_id: int | None = None
    group_name: str | None = None


class PlayerList(BaseModel):
    items: list[PlayerOut]


class PlayerMergeOut(BaseModel):
    player: PlayerOut
    #: Results re-pointed to the target player (not counting the combined ones).
    moved_results: int
    #: Plays that held both players: their two results were combined into one.
    combined_results: int


# --- play groups ------------------------------------------------------------------------

GROUP_COLOUR = Annotated[str | None, Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")]


class PlayGroupCreate(_Body):
    name: Annotated[str, Field(min_length=1, max_length=64, description="Not blank.")]
    colour: GROUP_COLOUR = None

    _name = field_validator("name")(_strip)


class PlayGroupUpdate(_Body):
    """Fields to change; omitted stays, ``colour: null`` clears it."""

    name: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    colour: GROUP_COLOUR = None
    archived: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("name cannot be null")
        return _strip(value)

    @field_validator("archived")
    @classmethod
    def _archived(cls, value: bool | None) -> bool:
        if value is None:
            raise ValueError("archived cannot be null")
        return value


class PlayGroupOut(BaseModel):
    id: int
    name: str
    colour: str | None
    archived: bool
    created_at: datetime
    #: Plays tagged with this group.
    play_count: int


class PlayGroupList(BaseModel):
    items: list[PlayGroupOut]


# --- plays -------------------------------------------------------------------------------


class PlayResultIn(_Body):
    player_id: int
    score: float | None = None
    rank: int | None = Field(default=None, ge=1, description="1 is first place.")
    is_winner: bool | None = Field(
        default=None, description="Leave unset to derive it from ranks or scores."
    )
    team: str | None = Field(default=None, max_length=64)


class PlayCreate(_Body):
    game_id: int
    played_at: datetime
    duration_minutes: int | None = Field(default=None, ge=0, le=100_000)
    location: str | None = Field(default=None, max_length=256)
    notes: str | None = Field(default=None, max_length=10_000)
    cooperative: bool = False
    group_id: int | None = Field(default=None, description="A play group of yours, or none.")
    results: list[PlayResultIn] = Field(min_length=1, description="At least one result.")


class PlayUpdate(_Body):
    """Fields to change. ``results``, when given, replaces the whole list."""

    game_id: int | None = None
    played_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=0, le=100_000)
    location: str | None = Field(default=None, max_length=256)
    notes: str | None = Field(default=None, max_length=10_000)
    cooperative: bool | None = None
    #: ``null`` removes the play from its group (the play is kept).
    group_id: int | None = None
    results: list[PlayResultIn] | None = Field(default=None, min_length=1)

    @field_validator("game_id", "played_at", "cooperative")
    @classmethod
    def _not_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("cannot be null")
        return value


class PlayResultOut(BaseModel):
    player_id: int
    player_name: str
    score: float | None
    rank: int | None
    is_winner: bool
    team: str | None


class PlayWinnerOut(BaseModel):
    player_id: int
    player_name: str


class PlayOut(BaseModel):
    id: int
    game_id: int
    game_name: str
    played_at: datetime
    duration_minutes: int | None
    location: str | None
    notes: str | None
    cooperative: bool
    #: The play group, or ``null`` when the play is untagged.
    group_id: int | None
    group_name: str | None
    created_at: datetime
    updated_at: datetime
    results: list[PlayResultOut]
    #: The players with ``is_winner`` (empty when nobody won).
    winners: list[PlayWinnerOut]


class PlayPage(BaseModel):
    items: list[PlayOut]
    total: int
    limit: int
    offset: int


GameSort = Literal["name", "last_played", "plays", "year"]
ArchivedFilter = Literal["exclude", "include", "only"]
