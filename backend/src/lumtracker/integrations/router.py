"""HTTP API: admin endpoints for connectors and instances, and the public webhook receiver."""

from __future__ import annotations

import json
from datetime import datetime
from email import message_from_bytes, policy
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user, public, require_admin
from lumtracker.db import get_session
from lumtracker.integrations import service
from lumtracker.integrations.base import MediaRef
from lumtracker.integrations.crypto import SecretBox
from lumtracker.integrations.engine import InstanceMediaInfo, SyncEngine
from lumtracker.integrations.errors import (
    ConfigInvalid,
    CredentialError,
    InstanceDisabled,
    IntegrationBusy,
    UnknownInstance,
    UnknownIntegration,
    WebhookQueueFull,
)
from lumtracker.integrations.schema import ConfigField, describe_fields, public_values
from lumtracker.models import (
    ConflictPolicy,
    IntegrationInstance,
    Media,
    SyncDirection,
    SyncLog,
    User,
)

router = APIRouter(
    prefix="/api/integrations", tags=["integrations"], dependencies=[Depends(require_admin)]
)
webhook_router = APIRouter(prefix="/api/integrations", tags=["integrations"])

WEBHOOK_HEADER = "x-webhook-secret"
_STRIPPED_HEADERS = frozenset({WEBHOOK_HEADER, "authorization", "cookie", "x-api-key"})


def _engine(request: Request) -> SyncEngine:
    engine: SyncEngine = request.app.state.integrations
    return engine


def _box(request: Request) -> SecretBox:
    box: SecretBox = request.app.state.secret_box
    return box


Engine = Annotated[SyncEngine, Depends(_engine)]
Box = Annotated[SecretBox, Depends(_box)]
Session = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[User, Depends(require_admin)]


# -- schemas ------------------------------------------------------------------------------


class CapabilitiesOut(BaseModel):
    """What a connector can do."""

    supports_in: bool
    supports_out: bool
    supports_webhook: bool


class ConnectorOut(BaseModel):
    """An installed connector type and the form to configure it."""

    id: str
    name: str
    description: str
    capabilities: CapabilitiesOut
    fields: list[ConfigField]


class InstanceCreate(BaseModel):
    """Create an instance. ``config`` is validated against the connector's schema."""

    integration_id: str
    name: str = Field(min_length=1, max_length=100)
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    direction: SyncDirection = SyncDirection.IN
    conflict_policy: ConflictPolicy = ConflictPolicy.LUMTRACKER_WINS
    #: Minutes between automatic runs; omitted/null means manual (and webhook) only.
    interval_minutes: int | None = None


class InstanceUpdate(BaseModel):
    """Partial update: omitted keys are unchanged; blank secrets in ``config`` are kept."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    config: dict[str, Any] | None = None
    enabled: bool | None = None
    direction: SyncDirection | None = None
    conflict_policy: ConflictPolicy | None = None
    interval_minutes: int | None = None


class InstanceOut(BaseModel):
    """An instance. Secrets are never included; ``secrets_set`` says which are stored."""

    id: int
    integration_id: str
    integration_name: str | None
    name: str
    enabled: bool
    direction: SyncDirection
    conflict_policy: ConflictPolicy
    interval_minutes: int | None
    config: dict[str, Any]
    secrets_set: dict[str, bool]
    webhook_enabled: bool
    webhook_path: str | None
    #: Plaintext webhook secret: present only in the response that created or rotated it.
    webhook_secret: str | None = None
    running: bool
    created_at: datetime
    last_started_at: datetime | None
    last_finished_at: datetime | None
    last_status: str | None
    last_error: str | None
    last_summary: str | None
    run_count: int
    success_count: int
    failure_count: int


class ConnectionOut(BaseModel):
    """Result of a connection test."""

    ok: bool
    message: str
    details: dict[str, str]


class ItemErrorOut(BaseModel):
    """One failed item of a run."""

    item: str
    message: str


class SyncLogOut(BaseModel):
    """One run of an instance."""

    id: int
    trigger: str
    direction: str
    started_at: datetime
    finished_at: datetime | None
    status: str
    created: int
    updated: int
    skipped: int
    conflicts: int
    failed: int
    summary: str | None
    error: str | None
    item_errors: list[ItemErrorOut]


def _out(
    engine: SyncEngine, row: IntegrationInstance, *, webhook_secret: str | None = None
) -> InstanceOut:
    cls = engine.classes.get(row.integration_id)
    if cls is not None:
        values, flags = public_values(cls.config_model, row.config)
    else:
        values, flags = {}, {}
    return InstanceOut(
        id=row.id,
        integration_id=row.integration_id,
        integration_name=cls.name if cls else None,
        name=row.name,
        enabled=row.enabled,
        direction=row.direction,
        conflict_policy=row.conflict_policy,
        interval_minutes=row.interval_minutes,
        config=values,
        secrets_set=flags,
        webhook_enabled=row.webhook_secret_hash is not None,
        webhook_path=f"/api/integrations/webhook/{row.id}" if row.webhook_secret_hash else None,
        webhook_secret=webhook_secret,
        running=engine.is_running(row.id),
        created_at=row.created_at,
        last_started_at=row.last_started_at,
        last_finished_at=row.last_finished_at,
        last_status=row.last_status,
        last_error=row.last_error,
        last_summary=row.last_summary,
        run_count=row.run_count,
        success_count=row.success_count,
        failure_count=row.failure_count,
    )


def _invalid(exc: ConfigInvalid) -> HTTPException:
    return HTTPException(422, "; ".join(f"{e['field']}: {e['message']}" for e in exc.errors))


async def _get(session: AsyncSession, instance_id: int) -> IntegrationInstance:
    try:
        return await service.get_instance(session, instance_id)
    except UnknownInstance:
        raise HTTPException(404, "Integration instance not found") from None


# -- connectors ---------------------------------------------------------------------------


@router.get("")
async def list_connectors(engine: Engine) -> list[ConnectorOut]:
    """Installed connector types with their configuration form."""
    return [
        ConnectorOut(
            id=cls.id,
            name=cls.name,
            description=cls.description,
            capabilities=CapabilitiesOut(
                supports_in=cls.capabilities.supports_in,
                supports_out=cls.capabilities.supports_out,
                supports_webhook=cls.capabilities.supports_webhook,
            ),
            fields=describe_fields(cls.config_model),
        )
        for cls in sorted(engine.classes.values(), key=lambda c: c.id)
    ]


# -- instances ----------------------------------------------------------------------------


@router.get("/instances")
async def list_instances(engine: Engine, session: Session) -> list[InstanceOut]:
    """Every configured instance with its last-run information."""
    return [_out(engine, r) for r in await service.list_instances(session)]


@router.post("/instances", status_code=201)
async def create_instance(
    body: InstanceCreate, engine: Engine, box: Box, session: Session, admin: Admin
) -> InstanceOut:
    """Create an instance for the calling administrator's library."""
    try:
        row, secret = await service.create_instance(
            session,
            engine.classes,
            box,
            integration_id=body.integration_id,
            name=body.name,
            user_id=admin.id,
            config=body.config,
            enabled=body.enabled,
            direction=body.direction,
            conflict_policy=body.conflict_policy,
            interval_minutes=body.interval_minutes,
        )
    except UnknownIntegration:
        raise HTTPException(404, f"Unknown integration {body.integration_id!r}") from None
    except ConfigInvalid as exc:
        raise _invalid(exc) from None
    await session.commit()
    return _out(engine, row, webhook_secret=secret)


@router.get("/instances/{instance_id}")
async def get_instance(instance_id: int, engine: Engine, session: Session) -> InstanceOut:
    """One instance."""
    return _out(engine, await _get(session, instance_id))


@router.patch("/instances/{instance_id}")
async def update_instance(
    instance_id: int, body: InstanceUpdate, engine: Engine, box: Box, session: Session
) -> InstanceOut:
    """Partially update an instance."""
    row = await _get(session, instance_id)
    changes = body.model_dump(exclude_unset=True)
    for key in ("name", "enabled", "direction", "conflict_policy"):
        if key in changes and changes[key] is None:
            del changes[key]  # these columns are not nullable: null means "unchanged"
    try:
        await service.update_instance(session, engine.classes, box, row, changes)
    except ConfigInvalid as exc:
        raise _invalid(exc) from None
    except CredentialError as exc:
        raise HTTPException(409, f"{exc}; re-enter the secret values") from None
    except UnknownIntegration:
        raise HTTPException(409, "This connector is not installed") from None
    await session.commit()
    return _out(engine, row)


@router.delete("/instances/{instance_id}", status_code=204)
async def delete_instance(instance_id: int, engine: Engine, session: Session) -> None:
    """Delete an instance and its sync log."""
    row = await _get(session, instance_id)
    if engine.is_running(instance_id):
        raise HTTPException(409, "A sync is running; try again when it has finished")
    await service.delete_instance(session, row)
    await session.commit()


@router.post("/instances/{instance_id}/test")
async def test_instance(instance_id: int, engine: Engine, session: Session) -> ConnectionOut:
    """Check the instance's connection settings."""
    await _get(session, instance_id)
    status = await engine.test_connection(instance_id)
    return ConnectionOut(ok=status.ok, message=status.message, details=status.details)


@router.post("/instances/{instance_id}/run", status_code=202)
async def run_instance(instance_id: int, engine: Engine, session: Session) -> InstanceOut:
    """Start a sync now in the background (poll the instance or its logs)."""
    row = await _get(session, instance_id)
    if not row.enabled:
        raise HTTPException(409, "The instance is disabled")
    try:
        engine.start_in_background(instance_id, "manual")
    except IntegrationBusy:
        raise HTTPException(409, "A sync is already running") from None
    return _out(engine, row)


@router.get("/instances/{instance_id}/logs")
async def instance_logs(
    instance_id: int, session: Session, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[SyncLogOut]:
    """Recent runs, newest first."""
    await _get(session, instance_id)
    stmt = (
        select(SyncLog)
        .where(SyncLog.instance_id == instance_id)
        .order_by(SyncLog.id.desc())
        .limit(limit)
    )
    return [
        SyncLogOut(
            id=r.id,
            trigger=r.trigger,
            direction=r.direction,
            started_at=r.started_at,
            finished_at=r.finished_at,
            status=r.status,
            created=r.created,
            updated=r.updated,
            skipped=r.skipped,
            conflicts=r.conflicts,
            failed=r.failed,
            summary=r.summary,
            error=r.error,
            item_errors=[ItemErrorOut(**e) for e in r.item_errors],
        )
        for r in (await session.execute(stmt)).scalars()
    ]


@router.post("/instances/{instance_id}/webhook-secret")
async def rotate_webhook_secret(instance_id: int, engine: Engine, session: Session) -> InstanceOut:
    """Create or replace the webhook secret; the response shows it once."""
    row = await _get(session, instance_id)
    try:
        secret = service.set_webhook_secret(row, engine.classes)
    except ConfigInvalid as exc:
        raise _invalid(exc) from None
    await session.commit()
    return _out(engine, row, webhook_secret=secret)


@router.delete("/instances/{instance_id}/webhook-secret")
async def disable_webhook(instance_id: int, engine: Engine, session: Session) -> InstanceOut:
    """Turn the webhook off (no secret can authenticate afterwards)."""
    row = await _get(session, instance_id)
    service.clear_webhook_secret(row)
    await session.commit()
    return _out(engine, row)


# -- public webhook -----------------------------------------------------------------------


def _denied() -> HTTPException:
    """The single response for every authentication failure (nothing reveals which)."""
    return HTTPException(401, "Invalid webhook credentials")


async def _read_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise HTTPException(413, "Webhook body too large")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise HTTPException(413, "Webhook body too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _decode_multipart(content_type: str, raw: bytes) -> object:
    """The JSON in the ``payload`` field of a ``multipart/form-data`` body (Plex's format).

    Other parts (a thumbnail, say) are ignored. Runs on the already size-limited body.
    """
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n"
    try:
        message = message_from_bytes(header.encode("utf-8", "replace") + raw, policy=policy.HTTP)
        parts = list(message.iter_parts()) if message.is_multipart() else []
        for part in parts:
            if part.get_param("name", header="content-disposition") == "payload":
                return json.loads(bytes(part.get_payload(decode=True)))
    except (ValueError, TypeError, LookupError):
        raise HTTPException(400, "Webhook payload must be JSON") from None
    raise HTTPException(400, "Webhook form has no 'payload' field")


@webhook_router.post("/webhook/{instance_id}", status_code=202)
@public
async def receive_webhook(
    instance_id: int,
    request: Request,
    engine: Engine,
    session: Session,
    x_webhook_secret: Annotated[str | None, Header()] = None,
    token: Annotated[str | None, Query()] = None,
) -> dict[str, str]:
    """Receive an event from a remote system.

    Authenticated by the instance's webhook secret (``X-Webhook-Secret`` header, or
    ``?token=``). The body is JSON, or ``multipart/form-data`` with a JSON ``payload`` field
    (what Plex sends). Every failure (unknown instance, disabled instance, webhook off, wrong or
    missing secret) is the same ``401``. The sync runs in the background.
    """
    host = request.client.host if request.client else "unknown"
    key = f"{host}:{instance_id}"
    limiter = engine.webhook_limiter
    if limiter.retry_after(key) is not None:
        raise HTTPException(429, "Too many requests", headers={"Retry-After": "60"})
    limiter.record_failure(key)  # counts every request: a sliding window, not just failures
    instance = await service.authenticate_webhook(
        session, engine.classes, instance_id, x_webhook_secret or token
    )
    if instance is None:
        raise _denied()
    raw = await _read_body(request, request.app.state.settings.integrations.webhook_max_bytes)
    payload: object
    if request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        payload = _decode_multipart(request.headers["content-type"], raw)
    else:
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise HTTPException(400, "Webhook body must be JSON") from None
    if not isinstance(payload, dict):
        raise HTTPException(400, "Webhook body must be a JSON object")
    headers = {
        k.lower(): v for k, v in request.headers.items() if k.lower() not in _STRIPPED_HEADERS
    }
    try:
        engine.submit_webhook(instance_id, payload, headers)
    except WebhookQueueFull:
        raise HTTPException(
            429, "Too many pending webhooks", headers={"Retry-After": "30"}
        ) from None
    except InstanceDisabled:  # pragma: no cover - checked by authenticate_webhook
        raise _denied() from None
    return {"status": "accepted"}


# --- per-media information (any signed-in user) ----------------------------------------------

media_router = APIRouter(prefix="/api/media", tags=["integrations"])


class MediaLinkOut(BaseModel):
    """A deep link supplied by a connector."""

    label: str
    url: str


class UnitStateOut(BaseModel):
    """Availability of one unit on the remote."""

    season_number: int
    number: float
    state: str
    detail: str | None


class MediaIntegrationOut(BaseModel):
    """What one integration instance says about a media item."""

    instance_id: int
    instance_name: str
    integration_id: str
    integration_name: str
    status: str | None
    summary: str | None
    links: list[MediaLinkOut]
    units: list[UnitStateOut]
    error: str | None


@media_router.get("/{media_id}/integrations", response_model=list[MediaIntegrationOut])
async def media_integrations(
    media_id: int,
    engine: Engine,
    session: Session,
    _: Annotated[User, Depends(current_user)],
) -> list[MediaIntegrationOut]:
    """Links and availability for a media item from every enabled integration that knows it.

    A failing integration is reported with ``error`` rather than failing the request.
    """
    media = await session.get(Media, media_id)
    if media is None:
        raise HTTPException(404, "Media not found")
    ref = MediaRef(
        media_id=media.id,
        media_type=media.media_type.value,
        title=media.title,
        external_ids={e.provider: e.external_id for e in media.external_ids},
    )
    return [_media_out(answer) for answer in await engine.media_info(ref)]


def _media_out(answer: InstanceMediaInfo) -> MediaIntegrationOut:
    info = answer.info
    return MediaIntegrationOut(
        instance_id=answer.instance_id,
        instance_name=answer.instance_name,
        integration_id=answer.integration_id,
        integration_name=answer.integration_name,
        status=info.status if info else None,
        summary=info.summary if info else None,
        links=[MediaLinkOut(label=x.label, url=x.url) for x in (info.links if info else [])],
        units=[
            UnitStateOut(
                season_number=u.season_number,
                number=u.number,
                state=u.state,
                detail=u.detail,
            )
            for u in (info.units if info else [])
        ],
        error=answer.error,
    )
