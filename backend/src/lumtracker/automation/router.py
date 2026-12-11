"""HTTP API: a user's own automation rules (list, create, update, delete)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import AutomationRule, AutomationRun, LibraryEntry, User
from lumtracker.preferences.service import get_title_language, localized_titles
from lumtracker.titles import display_title

router = APIRouter(prefix="/api/automation", tags=["automation"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


class RuleCreate(BaseModel):
    """Create a rule. It is created **disabled** unless ``enabled`` is sent."""

    name: str | None = Field(default=None, max_length=100)
    #: Omit (null) for "every item I am watching"; otherwise one item in your library.
    media_id: int | None = None
    notify: bool = False
    search: bool = False
    enabled: bool = False


class RuleUpdate(BaseModel):
    """Partial update; omitted keys are unchanged."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    notify: bool | None = None
    search: bool | None = None
    enabled: bool | None = None


class RuleOut(BaseModel):
    """A rule and how often it has acted."""

    id: int
    name: str
    media_id: int | None
    media_title: str | None
    enabled: bool
    notify: bool
    search: bool
    created_at: datetime
    runs_ok: int
    runs_failed: int
    last_run_at: datetime | None
    last_error: str | None


async def _out(session: AsyncSession, rule: AutomationRule) -> RuleOut:
    language = await get_title_language(session, rule.user_id)
    title = (
        (await localized_titles(session, [rule.media_id], language)).get(rule.media_id)
        if rule.media_id is not None
        else None
    )
    rows = await session.execute(
        select(AutomationRun.status, func.count())
        .where(AutomationRun.rule_id == rule.id)
        .group_by(AutomationRun.status)
    )
    counts = {status: count for status, count in rows}
    last = await session.scalar(
        select(AutomationRun)
        .where(AutomationRun.rule_id == rule.id)
        .order_by(AutomationRun.id.desc())
        .limit(1)
    )
    failed = await session.scalar(
        select(AutomationRun)
        .where(AutomationRun.rule_id == rule.id, AutomationRun.status == "failed")
        .order_by(AutomationRun.id.desc())
        .limit(1)
    )
    return RuleOut(
        id=rule.id,
        name=rule.name,
        media_id=rule.media_id,
        media_title=title,
        enabled=rule.enabled,
        notify=rule.notify,
        search=rule.search,
        created_at=rule.created_at,
        runs_ok=counts.get("ok", 0),
        runs_failed=counts.get("failed", 0),
        last_run_at=last.created_at if last else None,
        last_error=failed.detail if failed else None,
    )


async def _own(session: AsyncSession, user: User, rule_id: int) -> AutomationRule:
    rule = await session.get(AutomationRule, rule_id)
    if rule is None or rule.user_id != user.id:
        raise HTTPException(404, "Rule not found")
    return rule


@router.get("/rules", response_model=list[RuleOut])
async def list_rules(session: DbSession, user: CurrentUser) -> list[RuleOut]:
    """Your rules, oldest first."""
    rules = await session.scalars(
        select(AutomationRule).where(AutomationRule.user_id == user.id).order_by(AutomationRule.id)
    )
    return [await _out(session, r) for r in rules]


@router.post("/rules", response_model=RuleOut, status_code=201)
async def create_rule(body: RuleCreate, session: DbSession, user: CurrentUser) -> RuleOut:
    """Create a rule for one library item, or for every item you are watching."""
    name = body.name
    if body.media_id is not None:
        entry = await session.scalar(
            select(LibraryEntry).where(
                LibraryEntry.user_id == user.id, LibraryEntry.media_id == body.media_id
            )
        )
        if entry is None:
            raise HTTPException(404, "That item is not in your library")
        language = await get_title_language(session, user.id)
        name = name or display_title(entry.media.titles, entry.media.title, language)
    rule = AutomationRule(
        user_id=user.id,
        media_id=body.media_id,
        name=name or "Items I am watching",
        enabled=body.enabled,
        notify=body.notify,
        search=body.search,
    )
    session.add(rule)
    await session.commit()
    return await _out(session, rule)


@router.patch("/rules/{rule_id}", response_model=RuleOut)
async def update_rule(
    rule_id: int, body: RuleUpdate, session: DbSession, user: CurrentUser
) -> RuleOut:
    """Change a rule's name, actions or enabled state."""
    rule = await _own(session, user, rule_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(rule, key, value)
    await session.commit()
    return await _out(session, rule)


@router.delete("/rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: int, session: DbSession, user: CurrentUser) -> Response:
    """Delete a rule and its run history."""
    rule = await _own(session, user, rule_id)
    await session.delete(rule)
    await session.commit()
    return Response(status_code=204)
