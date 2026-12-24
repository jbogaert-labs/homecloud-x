"""Scrobbelen naar ListenBrainz (18-12), per gebruiker en optioneel.

- **Koppelen:** PUT /api/v1/media/listenbrainz {token}: het token (listenbrainz.org → Settings →
  User token) wordt eerst getest (GET /1/validate-token). Werkt het niet: 422
  listenbrainz_token en niets bewaard; onbereikbaar: 503 listenbrainz_unreachable, ook niets
  bewaard. Het token staat versleuteld in listenbrainz_link (providers/secrets.seal, met de
  gebruiker in de naam als associated data) en nooit in een antwoord, een log of een adres.
- **Wat gaat:** alleen luisterbeurten van het account zelf (profiel ""), van na het koppelen
  (listens.record zet lb = wait). Ontkoppelen haalt wat nog wacht uit de rij (lb = NULL).
- **Sturen:** de job media.listenbrainz (rij media_net, één per gebruiker) stuurt wat wacht in
  stukken van hooguit BATCH (POST /1/submit-listens: "single" voor één, anders "import"), met
  artiest, titel, album, duur, tracknummer en de MusicBrainz-ids uit de tags als die er zijn.
  200: sent. 401: de koppeling krijgt ok=false (error "token") en alles blijft wachten tot er een
  nieuw token is. 429 of 5xx of geen netwerk: Defer (Retry-After). 400: deze stukken krijgen fail
  (ListenBrainz wil ze nooit). Zonder artiest of titel: skip.
- Het adres is PLATFORM_LISTENBRAINZ_URL (standaard https://api.listenbrainz.org), voor wie een
  eigen ListenBrainz draait.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import uuid
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__, errors, jobs
from app.config import Settings
from app.db import get_engine
from app.media import music
from app.media.providers import secrets
from app.media.providers.http import retry_after
from app.models import ListenBrainzLink, MediaAlbum, MediaItem, MediaListen, MediaProbe, Node

log = logging.getLogger("platform.media.listenbrainz")

JOB = "media.listenbrainz"
LANE = "media_net"
BATCH = 100  # ListenBrainz neemt hooguit 1000 per keer; 100 houdt een verzoek klein
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
CLIENT = "HomeCloud-X"
# Een token van ListenBrainz is een UUID; alles daarbuiten gaat nooit naar buiten
TOKEN_FORMAT = re.compile(r"^[A-Za-z0-9-]{8,100}$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TEXT_MAX = 500

RECORDING = ("musicbrainz_trackid", "musicbrainz track id", "musicbrainz_recordingid")
RELEASE = ("musicbrainz_albumid", "musicbrainz album id", "musicbrainz_album_id")
ARTISTS = ("musicbrainz_artistid", "musicbrainz artist id", "musicbrainz_artist_id")


def _name(user_id: uuid.UUID) -> str:
    return f"listenbrainz:{user_id}"


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class LinkIn(BaseModel):
    """PUT /api/v1/media/listenbrainz."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=8, max_length=100, repr=False)


class LinkState(BaseModel):
    """GET /api/v1/media/listenbrainz: nooit het token zelf."""

    connected: bool = False
    username: str | None = None
    ok: bool = True
    error: str | None = None
    waiting: int = 0
    sent: int = 0
    last_sent_at: dt.datetime | None = None


class Unreachable(Exception):  # noqa: N818
    def __init__(self, seconds: float = 60.0):
        super().__init__("listenbrainz")
        self.seconds = seconds


def token_error():
    return errors.fail(422, "listenbrainz_token", "ListenBrainz kent dit token niet")


def unreachable_error():
    return errors.fail(503, "listenbrainz_unreachable", "ListenBrainz is nu niet bereikbaar")


# --- puur: wat er naar ListenBrainz gaat ---------------------------------------------------------


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())[:TEXT_MAX]
    return text or None


def _mbid(tags: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    value = (music.tag(tags, keys) or "").strip().lower()
    return value if UUID_RE.match(value) else None


def _mbids(tags: dict[str, Any]) -> list[str]:
    raw = music.tag(tags, ARTISTS) or ""
    out = []
    for part in re.split(r"[;/,\s]+", raw.lower()):
        if UUID_RE.match(part) and part not in out:
            out.append(part)
    return out


def listen_payload(
    listened_at: dt.datetime,
    *,
    artist: str | None,
    title: str | None,
    album: str | None = None,
    duration_ms: int | None = None,
    track: int | None = None,
    tags: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Eén listen voor /1/submit-listens, of None (zonder artiest of titel)."""
    artist, title = _clean(artist), _clean(title)
    if not artist or not title:
        return None
    tags = tags if isinstance(tags, dict) else {}
    info: dict[str, Any] = {
        "media_player": CLIENT,
        "submission_client": CLIENT,
        "submission_client_version": __version__,
    }
    if duration_ms and duration_ms > 0:
        info["duration_ms"] = int(duration_ms)
    if track:
        info["tracknumber"] = int(track)
    if mbid := _mbid(tags, RECORDING):
        info["recording_mbid"] = mbid
    if mbid := _mbid(tags, RELEASE):
        info["release_mbid"] = mbid
    if mbids := _mbids(tags):
        info["artist_mbids"] = mbids
    meta: dict[str, Any] = {"artist_name": artist, "track_name": title, "additional_info": info}
    if album := _clean(album):
        meta["release_name"] = album
    if listened_at.tzinfo is None:
        listened_at = listened_at.replace(tzinfo=dt.UTC)
    return {"listened_at": int(listened_at.timestamp()), "track_metadata": meta}


def submit_body(listens: list[dict[str, Any]]) -> dict[str, Any]:
    return {"listen_type": "single" if len(listens) == 1 else "import", "payload": listens}


# --- naar buiten ---------------------------------------------------------------------------------


def _base(settings: Settings) -> str:
    return settings.listenbrainz_url.rstrip("/")


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Token {token}",
        "User-Agent": f"Platform/{__version__} (self-hosted)",
    }


async def validate(settings: Settings, token: str) -> str | None:
    """De gebruikersnaam bij dit token, of None (ListenBrainz kent het niet). Unreachable als
    ListenBrainz niet antwoordt."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get(f"{_base(settings)}/1/validate-token", headers=_headers(token))
    except httpx.HTTPError:
        raise Unreachable() from None
    if r.status_code in (400, 401, 403):
        return None
    if r.status_code != 200:
        raise Unreachable(retry_after(r.headers.get("retry-after")))
    try:
        data = r.json()
    except ValueError:
        raise Unreachable() from None
    if not isinstance(data, dict) or data.get("valid") is not True:
        return None
    return _clean(str(data.get("user_name") or "")) or "?"


async def submit(settings: Settings, token: str, listens: list[dict[str, Any]]) -> int:
    """De status van ListenBrainz (200, 400 of 401); Unreachable bij 429, 5xx of geen netwerk."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(
                f"{_base(settings)}/1/submit-listens",
                headers=_headers(token),
                json=submit_body(listens),
            )
    except httpx.HTTPError:
        raise Unreachable() from None
    if r.status_code == 429 or r.status_code >= 500:
        raise Unreachable(retry_after(r.headers.get("retry-after")))
    if r.status_code in (401, 403):
        return 401
    return 200 if r.status_code == 200 else 400


# --- de koppeling ------------------------------------------------------------------------------


async def state(session: AsyncSession, user_id: uuid.UUID) -> LinkState:
    link = await session.get(ListenBrainzLink, user_id)
    if link is None:
        return LinkState()
    waiting = await session.scalar(
        select(func.count())
        .select_from(MediaListen)
        .where(MediaListen.user_id == user_id, MediaListen.lb == "wait")
    )
    return LinkState(
        connected=True,
        username=link.username,
        ok=link.ok,
        error=link.error,
        waiting=int(waiting or 0),
        sent=link.sent,
        last_sent_at=link.last_sent_at,
    )


async def connect(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, token: str
) -> LinkState:
    """Test het token en bewaar het (de aanroeper commit niet: dit commit zelf, met de job)."""
    token = token.strip()
    if not TOKEN_FORMAT.match(token):
        raise token_error()
    try:
        username = await validate(settings, token)
    except Unreachable:
        raise unreachable_error() from None
    if username is None:
        raise token_error()
    sealed = secrets.seal(settings, _name(user_id), token)
    link = await session.get(ListenBrainzLink, user_id)
    if link is None:
        session.add(ListenBrainzLink(user_id=user_id, token=sealed, username=username))
    else:
        link.token, link.username, link.ok, link.error = sealed, username, True, None
    await kick(session, user_id)
    await session.commit()
    return await state(session, user_id)


async def disconnect(session: AsyncSession, user_id: uuid.UUID) -> None:
    link = await session.get(ListenBrainzLink, user_id)
    if link is not None:
        await session.delete(link)
    await session.execute(
        update(MediaListen)
        .where(MediaListen.user_id == user_id, MediaListen.lb == "wait")
        .values(lb=None)
    )
    await session.commit()


async def linked(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """Gaan nieuwe luisterbeurten van deze gebruiker naar ListenBrainz?"""
    return await session.get(ListenBrainzLink, user_id) is not None


async def kick(session: AsyncSession, user_id: uuid.UUID) -> None:
    """De job klaarzetten (in de transactie van de aanroeper)."""
    await jobs.enqueue(session, JOB, {"user": str(user_id)}, key=f"{JOB}:{user_id}")


# --- de job --------------------------------------------------------------------------------------


async def _batch(session: AsyncSession, user_id: uuid.UUID) -> list[tuple[MediaListen, Any]]:
    rows = await session.execute(
        select(
            MediaListen,
            MediaItem,
            MediaProbe.tags,
            MediaProbe.duration_ms,
            MediaAlbum.title,
        )
        .join(Node, Node.id == MediaListen.node_id)
        .outerjoin(MediaItem, MediaItem.node_id == Node.id)
        .outerjoin(MediaProbe, MediaProbe.blob_sha == Node.blob_id)
        .outerjoin(MediaAlbum, MediaAlbum.id == MediaItem.album_id)
        .where(MediaListen.user_id == user_id, MediaListen.lb == "wait")
        .order_by(MediaListen.listened_at, MediaListen.id)
        .limit(BATCH)
    )
    return [(row[0], row[1:]) for row in rows.all()]


async def send(maker: async_sessionmaker[AsyncSession], settings: Settings, user_id: uuid.UUID):
    """Eén ronde: stuurt één stuk; True als er daarna nog wacht."""
    async with maker() as session:
        link = await session.get(ListenBrainzLink, user_id)
        if link is None or not link.ok:
            return False
        token = secrets.unseal(settings, _name(user_id), link.token)
        if token is None:
            link.ok, link.error = False, "token"
            await session.commit()
            return False
        batch = await _batch(session, user_id)
        if not batch:
            return False
        payload: list[dict[str, Any]] = []
        ids: list[uuid.UUID] = []
        skipped: list[uuid.UUID] = []
        for listen, (item, tags, duration, album) in batch:
            entry = None
            if item is not None:
                track = music.track_of(item, tags, duration)
                entry = listen_payload(
                    listen.listened_at,
                    artist=track.artist,
                    title=track.title,
                    album=album,
                    duration_ms=duration,
                    track=track.track,
                    tags=tags,
                )
            if entry is None:
                skipped.append(listen.id)
            else:
                payload.append(entry)
                ids.append(listen.id)
        await session.commit()  # geen transactie open terwijl we naar buiten gaan
    status = 200
    if payload:
        try:
            status = await submit(settings, token, payload)
        except Unreachable as exc:
            raise jobs.Defer(max(exc.seconds, 30.0)) from None
    async with maker() as session:
        link = await session.get(ListenBrainzLink, user_id)
        if link is None:
            return False
        if skipped:
            await _mark(session, skipped, "skip")
        if status == 401:
            link.ok, link.error = False, "token"
            await session.commit()
            log.info("listenbrainz: token geweigerd")
            return False
        if ids:
            await _mark(session, ids, "sent" if status == 200 else "fail")
        if status == 200 and ids:
            link.sent += len(ids)
            link.last_sent_at = now()
            link.error = None
        elif status != 200:
            link.error = "rejected"
            log.info("listenbrainz: %d luisterbeurten geweigerd (400)", len(ids))
        await session.commit()
    return len(batch) >= BATCH


async def _mark(session: AsyncSession, ids: list[uuid.UUID], value: str) -> None:
    await session.execute(
        update(MediaListen)
        .where(MediaListen.id.in_(ids), MediaListen.lb == "wait")
        .values(lb=value)
    )


async def _run(settings: Settings, payload: dict[str, Any]) -> None:
    user_id = uuid.UUID(str(payload["user"]))
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    for _ in range(20):  # hooguit 2.000 per job; daarna een nieuwe
        if not await send(maker, settings, user_id):
            return
    async with maker() as session:
        await jobs.chain(session, JOB, {"user": str(user_id)}, key=f"{JOB}:{user_id}")
        await session.commit()


jobs.register(JOB, _run, lane=LANE, timeout=600.0)
