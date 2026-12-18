"""Telefoon koppelen (plugin telefoon, app/telefoon/service.py): je Android-telefoon en de web-app
samen, zoals KDE Connect. Meldingen van de telefoon rechtsonder in de web-app, de telefoon bedienen
(rinkelen, mediaknoppen, volume, klembord, link openen), bestanden over de cloud heen en weer, en
de afstandsbediening voor wat er speelt in een tabblad of app.

Voor de web-app en de app (met de login van de gebruiker; geen gasten):

GET    /api/v1/telefoon/overview                    → Overview: telefoons, spelers, de map
POST   /api/v1/telefoon/devices                     RegisterIn → {device, token, created}: de
                                                      app koppelt deze telefoon (eigen sleutel)
PATCH  /api/v1/telefoon/devices/{id}                {name} → DeviceOut
DELETE /api/v1/telefoon/devices/{id}                → 204 (sleutel ongeldig)
GET    /api/v1/telefoon/devices/{id}/notifications  → [NoteOut], nieuwste eerst
POST   /api/v1/telefoon/devices/{id}/commands       CommandIn → 204 (409 als de telefoon niet
                                                      verbonden is)
POST   /api/v1/telefoon/devices/{id}/file           {node_id} → 204: de telefoon downloadt het
GET    /api/v1/telefoon/folder                      → {id, name}: de map voor bestanden van en
                                                      naar de telefoon (wordt gemaakt)
GET    /api/v1/telefoon/players                     → [PlayerOut]: de spelers (afstandsbediening)
PUT    /api/v1/telefoon/players/{sid}               PlayerIn → 204: deze speler meldt zich
DELETE /api/v1/telefoon/players/{sid}               → 204: tabblad dicht
POST   /api/v1/telefoon/players/{sid}/control       ControlIn → 204

Voor de telefoon (Authorization: Bearer tp_..., de sleutel van POST /devices):

POST   /api/v1/telefoon/device/state                StateIn → 204: batterij, netwerk, wat speelt
POST   /api/v1/telefoon/device/notifications        NotesIn → 204: nieuwe, gewijzigde en
                                                      weggeklikte meldingen (of alles)
GET    /api/v1/telefoon/device/stream               text/event-stream: "event: opdracht" per
                                                      opdracht, ": ping" om de 25 s, "event: uit"
                                                      als de telefoon ontkoppeld is
PUT    /api/v1/telefoon/device/player               PlayerIn → 204: de app als speler (opdrachten
                                                      komen als "player" over de stroom)
DELETE /api/v1/telefoon/device/player               → 204
DELETE /api/v1/telefoon/device                      → 204: ontkoppeld op de telefoon

Fouten: 401 telefoon_token; 403 guest; 404 not_found, telefoon_player_gone; 409 telefoon_offline,
telefoon_off; 422 telefoon_bad_name, telefoon_bad_url, not_a_file.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors, events, plugins
from app.config import Settings, get_settings
from app.db import Session, get_engine
from app.models import PhoneLink, User
from app.routers import files as files_router
from app.routers.files import GUEST, Utc
from app.security import CurrentUser, download_token
from app.telefoon import service

router = APIRouter(prefix="/api/v1/telefoon", tags=["telefoon"])
Config = Annotated[Settings, Depends(get_settings)]

NOT_FOUND = {"message": "Deze telefoon bestaat niet (meer)", "code": "not_found"}
OFFLINE = (
    "telefoon_offline",
    "De telefoon is nu niet verbonden. Open de app of kijk of Telefoon koppelen aan staat.",
)
PING = 25.0
STREAM_MAX = 3600.0
RETRY_MS = 10_000


# --- Modellen ------------------------------------------------------------------------------------


class MediaOut(BaseModel):
    """Wat er op de telefoon speelt (de mediasessie die de telefoon als eerste toont)."""

    app: str = ""
    title: str = ""
    artist: str = ""
    playing: bool = False


class DeviceOut(BaseModel):
    id: uuid.UUID
    name: str
    model: str
    os: str
    app_version: str
    enabled: bool
    created_at: Utc
    last_seen_at: Utc | None = None
    battery: int | None = None
    charging: bool | None = None
    network: str = ""
    notifications: bool = False
    online: bool = False
    note_count: int = 0
    media: MediaOut | None = None


class PlayerOut(BaseModel):
    id: str
    name: str
    kind: str = "browser"
    page: str = ""
    status: str = "idle"
    title: str = ""
    subtitle: str = ""
    position: float | None = None
    duration: float | None = None
    volume: float | None = None
    can: list[str] = Field(default_factory=list)
    age: float = 0
    # Een speler op een gekoppelde telefoon (de app)
    device_id: str | None = None


class Overview(BaseModel):
    devices: list[DeviceOut]
    players: list[PlayerOut]
    folder: str


class RegisterIn(BaseModel):
    install_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")
    name: str = Field(default="", max_length=200)
    model: str = Field(default="", max_length=200)
    os: str = Field(default="", max_length=100)
    app_version: str = Field(default="", max_length=40)


class RegisterOut(BaseModel):
    device: DeviceOut
    token: str
    created: bool
    folder: str


class DevicePatch(BaseModel):
    name: str = Field(max_length=200)


class CommandIn(BaseModel):
    """Een opdracht aan de telefoon.

    - ring: laten rinkelen (ook op stil), met `text` als bericht; stop: stoppen
    - media: `action` play_pause, play, pause, next, previous of stop (de speler op de telefoon)
    - volume: `action` up, down of mute
    - clipboard: `text` op het klembord van de telefoon
    - url: `text` (http of https) openen op de telefoon
    - dismiss: de melding `key` wegklikken; reply: `text` als antwoord op melding `key`;
      action: knop `index` van melding `key`
    - sync: de telefoon stuurt alles opnieuw (meldingen, stand)
    """

    kind: Literal[
        "ring", "stop", "media", "volume", "clipboard", "url", "dismiss", "reply", "action", "sync"
    ]
    action: str = Field(default="", max_length=20)
    text: str = Field(default="", max_length=4000)
    key: str = Field(default="", max_length=300)
    index: int | None = Field(default=None, ge=0, le=10)


MEDIA_ACTIONS = {"play_pause", "play", "pause", "next", "previous", "stop"}
VOLUME_ACTIONS = {"up", "down", "mute"}


class FileIn(BaseModel):
    node_id: uuid.UUID


class FolderOut(BaseModel):
    id: uuid.UUID
    name: str


class NoteIn(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    app: str = Field(default="", max_length=200)
    app_name: str = Field(default="", max_length=100)
    title: str = Field(default="", max_length=300)
    text: str = Field(default="", max_length=2000)
    at: int = Field(default=0, ge=0)
    can_reply: bool = False
    can_dismiss: bool = True
    actions: list[Annotated[str, Field(max_length=60)]] = Field(default_factory=list, max_length=5)


class NoteOut(NoteIn):
    pass


class NotesIn(BaseModel):
    """`all`: dit is alles wat de telefoon nu toont (na het verbinden); anders alleen `posted`
    (nieuw of gewijzigd) en `removed` (sleutels die weg zijn)."""

    all: bool = False
    posted: list[NoteIn] = Field(default_factory=list, max_length=200)
    removed: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=200
    )


class MediaIn(BaseModel):
    app: str = Field(default="", max_length=100)
    title: str = Field(default="", max_length=300)
    artist: str = Field(default="", max_length=300)
    playing: bool = False


class StateIn(BaseModel):
    battery: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    network: str | None = Field(default=None, max_length=40)
    notifications: bool | None = None
    app_version: str | None = Field(default=None, max_length=40)
    # Wat er op de telefoon speelt; leeg (null) = niets
    media: MediaIn | None = None
    media_known: bool = False


class PlayerIn(BaseModel):
    name: str = Field(default="", max_length=120)
    kind: Literal["browser", "app", "tv"] = "browser"
    page: str = Field(default="", max_length=200)
    status: Literal["idle", "playing", "paused"] = "idle"
    title: str = Field(default="", max_length=300)
    subtitle: str = Field(default="", max_length=300)
    position: float | None = Field(default=None, ge=0, le=1_000_000)
    duration: float | None = Field(default=None, ge=0, le=1_000_000)
    volume: float | None = Field(default=None, ge=0, le=1)
    can: list[Annotated[str, Field(max_length=20)]] = Field(default_factory=list, max_length=20)


class PlayItem(BaseModel):
    """Wat de speler moet openen: een album (muziek) of een video (film of aflevering)."""

    kind: Literal["album", "video"]
    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    title: str = Field(default="", max_length=300)


class ControlIn(BaseModel):
    action: Literal[
        "play", "pause", "toggle", "next", "previous", "stop", "seek", "seekby", "volume", "open"
    ]
    value: float | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    item: PlayItem | None = None


# --- Hulp ----------------------------------------------------------------------------------------


def _no_guests(user: User) -> None:
    if user.role == "guest":
        raise errors.fail(403, **GUEST)


async def _own(session: AsyncSession, user: User, device_id: uuid.UUID) -> PhoneLink:
    device = await session.get(PhoneLink, device_id)
    if device is None or device.user_id != user.id:
        raise errors.fail(404, **NOT_FOUND)
    return device


async def _folder_name(session: AsyncSession) -> str:
    options = plugins.options_of(await plugins.read(session), service.PLUGIN)
    name = _clean_folder(str(options.get("folder") or ""))
    return name or service.FOLDER_DEFAULT


def _clean_folder(name: str) -> str:
    """Een geldige mapnaam (geen / of \\, geen stuurtekens, niet te lang)."""
    out = "".join(" " if c in "/\\" or not c.isprintable() else c for c in name)
    return " ".join(out.split()).strip(" .")[:120]


def _device_out(device: PhoneLink) -> DeviceOut:
    playing = service.media.get(device.id)
    return DeviceOut(
        id=device.id,
        name=device.name,
        model=device.model,
        os=device.os,
        app_version=device.app_version,
        enabled=device.token_hash is not None,
        created_at=device.created_at,
        last_seen_at=device.last_seen_at,
        battery=device.battery,
        charging=device.charging,
        network=device.network,
        notifications=device.notifications,
        online=service.online(device.id),
        note_count=service.notes.count(device.id),
        media=MediaOut(**playing) if playing else None,
    )


async def _device(request: Request, session: Session) -> PhoneLink:
    """De telefoon van de sleutel in Authorization (de endpoints onder /device)."""
    device = await service.device_for(session, service.bearer(request.headers.get("authorization")))
    if device is None:
        raise errors.fail(
            401,
            "telefoon_token",
            "Deze telefoon is niet (meer) gekoppeld",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return device


Device = Annotated[PhoneLink, Depends(_device)]


def _send(device: PhoneLink, command: dict[str, Any]) -> None:
    if device.token_hash is None:
        raise errors.fail(409, "telefoon_off", "Deze telefoon is ontkoppeld")
    if not service.send(device.id, {"id": str(uuid.uuid4()), **command}):
        raise errors.fail(409, *OFFLINE)


# --- Voor de web-app -----------------------------------------------------------------------------


@router.get("/overview")
async def overview(user: CurrentUser, session: Session) -> Overview:
    _no_guests(user)
    rows = (
        await session.scalars(
            select(PhoneLink).where(PhoneLink.user_id == user.id).order_by(PhoneLink.created_at)
        )
    ).all()
    folder = await _folder_name(session)
    return Overview(
        devices=[_device_out(d) for d in rows],
        players=[PlayerOut(**p) for p in service.players.list(user.id)],
        folder=folder,
    )


@router.post("/devices")
async def register(body: RegisterIn, user: CurrentUser, session: Session) -> RegisterOut:
    _no_guests(user)
    device, token, created = await service.register(
        session,
        user.id,
        body.install_id,
        name=body.name or body.model,
        model=body.model,
        os=body.os,
        app_version=body.app_version,
    )
    folder = await _folder_name(session)
    await session.commit()
    # Een stroom met de oude sleutel stopt bij de volgende controle
    service.changed(user.id, device.id)
    return RegisterOut(device=_device_out(device), token=token, created=created, folder=folder)


@router.patch("/devices/{device_id}")
async def rename(
    device_id: uuid.UUID, body: DevicePatch, user: CurrentUser, session: Session
) -> DeviceOut:
    _no_guests(user)
    device = await _own(session, user, device_id)
    name = service.clean_name(body.name)
    if not name:
        raise errors.fail(422, "telefoon_bad_name", "Geef de telefoon een naam")
    device.name = name
    await session.commit()
    service.changed(user.id, device.id)
    return _device_out(device)


@router.delete("/devices/{device_id}", status_code=204)
async def remove(device_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    _no_guests(user)
    device = await _own(session, user, device_id)
    await session.delete(device)
    await session.commit()
    service.disconnect(device_id)
    service.forget(device_id)
    if service.players.remove(user.id, service.device_sid(device_id)):
        service.players_changed(user.id)
    service.changed(user.id, device_id)
    return Response(status_code=204)


@router.get("/devices/{device_id}/notifications")
async def notifications(device_id: uuid.UUID, user: CurrentUser, session: Session) -> list[NoteOut]:
    _no_guests(user)
    device = await _own(session, user, device_id)
    return [NoteOut(**n) for n in service.notes.items(device.id)]


@router.post("/devices/{device_id}/commands", status_code=204)
async def command(
    device_id: uuid.UUID, body: CommandIn, user: CurrentUser, session: Session
) -> Response:
    _no_guests(user)
    device = await _own(session, user, device_id)
    out: dict[str, Any] = {"kind": body.kind}
    if body.kind == "ring":
        out["text"] = " ".join(body.text.split())[:300]
    elif body.kind == "media":
        if body.action not in MEDIA_ACTIONS:
            raise errors.fail(422, "telefoon_invalid", "Onbekende mediaknop")
        out["action"] = body.action
    elif body.kind == "volume":
        if body.action not in VOLUME_ACTIONS:
            raise errors.fail(422, "telefoon_invalid", "Onbekende volumeknop")
        out["action"] = body.action
    elif body.kind == "clipboard":
        out["text"] = body.text
    elif body.kind == "url":
        url = body.text.strip()
        if not url.lower().startswith(("http://", "https://")) or len(url) > 2000:
            raise errors.fail(422, "telefoon_bad_url", "Alleen een http- of https-adres")
        out["text"] = url
    elif body.kind in ("dismiss", "reply", "action"):
        note = service.notes.get(device.id, body.key)
        if note is None:
            raise errors.fail(404, "not_found", "Deze melding is er niet meer")
        out["key"] = body.key
        if body.kind == "reply":
            if not note.get("can_reply"):
                raise errors.fail(422, "telefoon_invalid", "Op deze melding kun je niet antwoorden")
            out["text"] = body.text[:2000]
        if body.kind == "action":
            if body.index is None or body.index >= len(note.get("actions") or []):
                raise errors.fail(422, "telefoon_invalid", "Deze knop bestaat niet")
            out["index"] = body.index
    await session.commit()
    _send(device, out)
    if body.kind == "dismiss":
        # Meteen weg in de web-app; de telefoon bevestigt het met removed
        if service.notes.remove(device.id, body.key):
            service.note_removed(user.id, device.id, body.key)
    return Response(status_code=204)


@router.post("/devices/{device_id}/file", status_code=204)
async def send_file(
    device_id: uuid.UUID, body: FileIn, user: CurrentUser, session: Session, settings: Config
) -> Response:
    """Een bestand uit Bestanden naar de telefoon: hij downloadt het met een kortlevende link
    (zoals een download in de browser) naar Downloads."""
    _no_guests(user)
    device = await _own(session, user, device_id)
    node = (await files_router.get_tree_access(session, user, body.node_id, "read")).node
    if node.kind != "file":
        raise errors.fail(422, "not_a_file", "Alleen bestanden kunnen worden gedownload")
    token = download_token(settings, user.id, node.id)
    name, size = node.name, node.size
    await session.commit()
    _send(
        device,
        {
            "kind": "file",
            "name": name,
            "size": size,
            "url": f"/api/v1/download/{node.id}?token={token}",
        },
    )
    return Response(status_code=204)


@router.get("/folder")
async def folder(user: CurrentUser, session: Session) -> FolderOut:
    """De map voor bestanden van en naar de telefoon, in je hoofdmap (gemaakt als ze er niet is)."""
    _no_guests(user)
    if not user.root_id:
        raise errors.fail(403, **GUEST)
    name = await _folder_name(session)
    found = await files_router.sibling(session, user.root_id, name)
    if found is not None and found.kind == "dir" and found.deleted_at is None:
        out = FolderOut(id=found.id, name=found.name)
        await session.commit()
        return out
    if found is not None:
        name = await files_router.free_name(session, user.root_id, name)
    made = await files_router.new_folder(
        user.root_id, files_router.NewFolder(name=name), user, session
    )
    return FolderOut(id=made.id, name=made.name)


# --- Afstandsbediening ---------------------------------------------------------------------------


@router.get("/players")
async def players(user: CurrentUser) -> list[PlayerOut]:
    _no_guests(user)
    return [PlayerOut(**p) for p in service.players.list(user.id)]


@router.put("/players/{sid}", status_code=204)
async def player_put(
    sid: Annotated[str, Path(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
    body: PlayerIn,
    user: CurrentUser,
) -> Response:
    _no_guests(user)
    data = body.model_dump()
    data["name"] = service.clean_name(body.name, "Browser")
    if service.players.put(user.id, sid, data):
        service.players_changed(user.id)
    return Response(status_code=204)


@router.delete("/players/{sid}", status_code=204)
async def player_delete(sid: str, user: CurrentUser) -> Response:
    _no_guests(user)
    if service.players.remove(user.id, sid[:64]):
        service.players_changed(user.id)
    return Response(status_code=204)


@router.post("/players/{sid}/control", status_code=204)
async def player_control(sid: str, body: ControlIn, user: CurrentUser) -> Response:
    _no_guests(user)
    if service.players.get(user.id, sid[:64]) is None:
        raise errors.fail(404, "telefoon_player_gone", "Deze speler is er niet meer")
    if body.action == "open" and body.item is None:
        raise errors.fail(422, "telefoon_invalid", "Kies wat er moet spelen")
    command: dict[str, Any] = {"action": body.action}
    if body.value is not None:
        command["value"] = body.value
    if body.item is not None:
        command["item"] = body.item.model_dump()
    found = service.players.get(user.id, sid[:64])
    device_id = (found or {}).get("device_id")
    if device_id:
        # De app op een gekoppelde telefoon: over de stroom van die telefoon
        if not service.send(
            uuid.UUID(device_id), {"id": str(uuid.uuid4()), "kind": "player", **command}
        ):
            raise errors.fail(409, *OFFLINE)
    else:
        service.control(user.id, sid[:64], command)
    return Response(status_code=204)


# --- Voor de telefoon ----------------------------------------------------------------------------


@router.post("/device/state", status_code=204)
async def state(body: StateIn, device: Device, session: Session) -> Response:
    service.apply_state(device, body.model_dump(exclude={"media", "media_known"}))
    if body.media_known:
        if body.media is None or not (body.media.title or body.media.app):
            service.media.pop(device.id, None)
        else:
            service.media[device.id] = body.media.model_dump()
    user_id, device_id = device.user_id, device.id
    await session.commit()
    service.changed(user_id, device_id)
    return Response(status_code=204)


@router.put("/device/player", status_code=204)
async def device_player(body: PlayerIn, device: Device) -> Response:
    """De app op de telefoon als speler (de muziekspeler van de app): de afstandsbediening stuurt
    haar opdrachten dan als "player" over de stroom van de telefoon."""
    data = body.model_dump()
    data["name"] = service.clean_name(body.name, device.name)
    data["kind"] = "app"
    data["device_id"] = str(device.id)
    if service.players.put(device.user_id, service.device_sid(device.id), data):
        service.players_changed(device.user_id)
    return Response(status_code=204)


@router.delete("/device/player", status_code=204)
async def device_player_delete(device: Device) -> Response:
    if service.players.remove(device.user_id, service.device_sid(device.id)):
        service.players_changed(device.user_id)
    return Response(status_code=204)


@router.post("/device/notifications", status_code=204)
async def device_notifications(body: NotesIn, device: Device, session: Session) -> Response:
    device.last_seen_at = datetime.now(UTC)
    user_id, device_id = device.user_id, device.id
    await session.commit()
    if body.all:
        service.notes.replace(device_id, [n.model_dump() for n in body.posted])
        service.changed(user_id, device_id)
        return Response(status_code=204)
    for key in body.removed:
        if service.notes.remove(device_id, key):
            service.note_removed(user_id, device_id, key)
    for note in body.posted:
        data = note.model_dump()
        data["title"] = service.clean_text(data["title"], 300)
        data["text"] = service.clean_text(data["text"], 2000)
        if service.notes.put(device_id, data):
            service.note_posted(user_id, device, data)
    service.changed(user_id, device_id)
    return Response(status_code=204)


@router.delete("/device", status_code=204)
async def switch_off(device: Device, session: Session) -> Response:
    """Ontkoppeld in de app: de sleutel weg; de telefoon blijft in de lijst tot je hem
    verwijdert."""
    device.token_hash = None
    device.notifications = False
    user_id, device_id = device.user_id, device.id
    await session.commit()
    service.disconnect(device_id)
    service.forget(device_id)
    if service.players.remove(user_id, service.device_sid(device_id)):
        service.players_changed(user_id)
    service.changed(user_id, device_id)
    return Response(status_code=204)


def _sse(kind: str, data: dict[str, Any]) -> str:
    return f"event: {kind}\ndata: {json.dumps(data, separators=(',', ':'), ensure_ascii=False)}\n\n"


async def _check(settings: Settings, device_id: uuid.UUID, token_hash: str) -> bool:
    """Mag de stroom nog open (zelfde sleutel, gebruiker niet geblokkeerd)? Een eigen, korte
    sessie: de stroom houdt geen databaseverbinding vast."""
    async with AsyncSession(get_engine(settings), expire_on_commit=False) as session:
        device = await session.scalar(
            select(PhoneLink)
            .join(User, User.id == PhoneLink.user_id)
            .where(PhoneLink.id == device_id, User.disabled_at.is_(None))
        )
        return device is not None and device.token_hash == token_hash


async def _stream(
    settings: Settings, device_id: uuid.UUID, user_id: uuid.UUID, token_hash: str
) -> AsyncIterator[str]:
    """Tot de server stopt, de telefoon weggaat, het uur om is (de telefoon verbindt dan opnieuw)
    of de sleutel niet meer geldt. Gaat de stroom dicht, dan zijn de meldingen en wat er speelde
    niet meer zeker: weg (de telefoon stuurt ze opnieuw bij het verbinden)."""
    try:
        async with aclosing(_stream_open(settings, device_id, user_id, token_hash)) as chunks:
            async for chunk in chunks:
                yield chunk
    finally:
        if not service.online(device_id):
            service.forget(device_id)
            if service.players.remove(user_id, service.device_sid(device_id)):
                service.players_changed(user_id)
        service.changed(user_id, device_id)


async def _stream_open(
    settings: Settings, device_id: uuid.UUID, user_id: uuid.UUID, token_hash: str
) -> AsyncIterator[str]:
    with events.hub.subscribe(device_id) as sub:
        service.changed(user_id, device_id)
        incoming = aiter(sub)
        yield f"retry: {RETRY_MS}\n\n"
        pending: asyncio.Future | None = None
        end = time.monotonic() + STREAM_MAX
        try:
            if not await _check(settings, device_id, token_hash):
                yield _sse("uit", {})
                return
            # Meteen alles laten sturen: de meldingen in het geheugen zijn er na een herstart niet
            yield _sse("opdracht", {"id": str(uuid.uuid4()), "kind": "sync"})
            while (left := end - time.monotonic()) > 0:
                pending = pending or asyncio.ensure_future(anext(incoming, None))
                done, _ = await asyncio.wait({pending}, timeout=min(PING, left))
                if done:
                    event, pending = pending.result(), None
                    if event is None:
                        return
                    if event["type"] == "uit":
                        yield _sse("uit", {})
                        return
                    if event["type"] == "opdracht":
                        yield _sse("opdracht", event["data"])
                    continue
                if not await _check(settings, device_id, token_hash):
                    yield _sse("uit", {})
                    return
                yield ": ping\n\n"
        finally:
            if pending is not None:
                pending.cancel()


@router.get("/device/stream")
async def stream(device: Device, session: Session, settings: Config) -> StreamingResponse:
    device.last_seen_at = datetime.now(UTC)
    device_id, token_hash = device.id, device.token_hash or ""
    user_id = device.user_id
    await session.commit()  # de stroom kan lang openstaan: geen databaseverbinding vasthouden
    return StreamingResponse(
        _stream(settings, device_id, user_id, token_hash),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
