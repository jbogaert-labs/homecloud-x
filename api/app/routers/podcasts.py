"""Podcasts (plugin podcasts, docs/podcasts.md): abonneren via RSS, automatisch downloaden en
verder luisteren waar je stopte.

GET    /api/v1/podcasts/feeds                        je abonnementen (met tellers)
POST   /api/v1/podcasts/feeds                        {url, auto_download, keep} → 201
PATCH  /api/v1/podcasts/feeds/{id}                   {auto_download?, keep?}
DELETE /api/v1/podcasts/feeds/{id}                   met de afleveringen en de bestanden
POST   /api/v1/podcasts/feeds/{id}/refresh           nu opnieuw ophalen
GET    /api/v1/podcasts/feeds/{id}/episodes          ?offset=&limit= (nieuwste eerst)
POST   /api/v1/podcasts/feeds/{id}/played            alles als gehoord
GET    /api/v1/podcasts/episodes?view=continue|new   verder luisteren, of nieuw (niet gehoord)
GET    /api/v1/podcasts/episodes/{id}
POST   /api/v1/podcasts/episodes/{id}/play           {url, position_s, duration_s}
PUT    /api/v1/podcasts/episodes/{id}/progress       {position_s, duration_s?, played?}
POST   /api/v1/podcasts/episodes/{id}/download       op de server zetten (blijft staan)
DELETE /api/v1/podcasts/episodes/{id}/download       van de server halen
GET    /api/v1/podcasts/audio/{token}                de audio (Range): het bestand, of van de bron
GET    /api/v1/podcasts/covers/{feed}/{sig}          de hoes (ondertekend adres, zonder login)
GET    /api/v1/podcasts/opml                         je abonnementen als OPML
POST   /api/v1/podcasts/opml                         OPML-bestand (multipart, veld file)

/audio heeft geen login nodig maar een token uit /play (12 uur, voor één aflevering): zo kan
een <audio> in de browser en ExoPlayer op Android het bestand halen zonder eigen koppen. Staat
de aflevering niet op de server, dan geeft de route de audio van de bron door (de CSP van de
web-app laat een <audio> niet naar een ander adres gaan).

Fouten: podcast_not_found, podcast_feed (de tekst zegt waarom), podcast_guest.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, Query, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app import errors
from app.config import Settings, get_settings
from app.db import Session
from app.models import PodcastEpisode, PodcastFeed, User
from app.podcasts import fetch, rss, service
from app.security import CurrentUser, _decode, _encode, active_user

router = APIRouter(prefix="/api/v1/podcasts", tags=["podcasts"])
Config = Annotated[Settings, Depends(get_settings)]

TOKEN_MINUTES = 12 * 60
OPML_MAX_BYTES = 2_000_000
# Zo dicht bij het einde (seconden, of 2 %) telt een aflevering als gehoord
END_MARGIN_S = 30


def _no_guest(user: User) -> None:
    if user.role == "guest":
        raise errors.fail(403, "podcast_guest", "Niet voor gasten")


def _missing() -> errors.HTTPException:
    return errors.fail(404, "podcast_not_found", "Niet gevonden")


async def _feed(session: AsyncSession, user: User, feed_id: uuid.UUID) -> PodcastFeed:
    feed = await session.get(PodcastFeed, feed_id)
    if feed is None or feed.owner_id != user.id:
        raise _missing()
    return feed


async def _episode(
    session: AsyncSession, user: User, episode_id: uuid.UUID
) -> tuple[PodcastEpisode, PodcastFeed]:
    row = (
        await session.execute(
            select(PodcastEpisode, PodcastFeed)
            .join(PodcastFeed, PodcastFeed.id == PodcastEpisode.feed_id)
            .where(PodcastEpisode.id == episode_id, PodcastFeed.owner_id == user.id)
        )
    ).first()
    if row is None:
        raise _missing()
    return row[0], row[1]


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()


def feed_out(feed: PodcastFeed, counts: dict[str, int] | None = None) -> dict[str, Any]:
    counts = counts or {}
    return {
        "id": str(feed.id),
        "url": feed.url,
        "title": feed.title,
        "author": feed.author,
        "description": feed.description,
        "image": feed.image,
        "cover": cover_url(get_settings(), feed),
        "link": feed.link,
        "auto_download": feed.auto_download,
        "keep": feed.keep,
        "refreshed_at": _iso(feed.refreshed_at),
        "refresh_error": feed.refresh_error,
        "episodes": counts.get("episodes", 0),
        "unplayed": counts.get("unplayed", 0),
        "downloaded": counts.get("downloaded", 0),
        "latest_at": counts.get("latest_at"),
    }


def episode_out(ep: PodcastEpisode, feed: PodcastFeed | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(ep.id),
        "feed_id": str(ep.feed_id),
        "title": ep.title,
        "description": ep.description,
        "published_at": _iso(ep.published_at),
        "duration_s": ep.duration_s,
        "image": ep.image or (feed.image if feed is not None else ""),
        "mime": ep.mime,
        "size": ep.file_size or ep.size,
        "downloaded": bool(ep.file),
        "pinned": ep.pinned,
        "download_error": ep.download_error,
        "position_s": ep.position_s,
        "played": ep.played,
        "listened_at": _iso(ep.listened_at),
    }
    if feed is not None:
        out["feed_title"] = feed.title
        out["cover"] = cover_url(get_settings(), feed)
    return out


async def _counts(session: AsyncSession, feed_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    if not feed_ids:
        return {}
    rows = (
        await session.execute(
            select(
                PodcastEpisode.feed_id,
                func.count(),
                func.sum(case((PodcastEpisode.played.is_(False), 1), else_=0)),
                func.sum(case((PodcastEpisode.file.is_not(None), 1), else_=0)),
                func.max(PodcastEpisode.published_at),
            )
            .where(PodcastEpisode.feed_id.in_(feed_ids))
            .group_by(PodcastEpisode.feed_id)
        )
    ).all()
    return {
        fid: {
            "episodes": n or 0,
            "unplayed": int(unplayed or 0),
            "downloaded": int(downloaded or 0),
            "latest_at": _iso(latest),
        }
        for fid, n, unplayed, downloaded, latest in rows
    }


# --- abonnementen ---------------------------------------------------------------------------


@router.get("/feeds")
async def list_feeds(user: CurrentUser, session: Session) -> list[dict[str, Any]]:
    feeds = (
        await session.scalars(
            select(PodcastFeed)
            .where(PodcastFeed.owner_id == user.id)
            .order_by(func.lower(PodcastFeed.title))
        )
    ).all()
    counts = await _counts(session, [f.id for f in feeds])
    return [feed_out(f, counts.get(f.id)) for f in feeds]


class FeedIn(BaseModel):
    url: str = Field(min_length=4, max_length=2000)
    auto_download: bool = False
    keep: int = Field(3, ge=1, le=service.KEEP_MAX)


@router.post("/feeds", status_code=201)
async def add_feed(body: FeedIn, user: CurrentUser, session: Session) -> dict[str, Any]:
    _no_guest(user)
    try:
        feed = await service.subscribe(
            session, user, body.url, auto_download=body.auto_download, keep=body.keep
        )
    except service.PodcastError as exc:
        raise errors.fail(400, "podcast_feed", str(exc)) from exc
    counts = await _counts(session, [feed.id])
    return feed_out(feed, counts.get(feed.id))


class FeedPatch(BaseModel):
    auto_download: bool | None = None
    keep: int | None = Field(None, ge=1, le=service.KEEP_MAX)


@router.patch("/feeds/{feed_id}")
async def patch_feed(
    feed_id: uuid.UUID, body: FeedPatch, user: CurrentUser, session: Session
) -> dict[str, Any]:
    feed = await _feed(session, user, feed_id)
    if body.auto_download is not None:
        feed.auto_download = body.auto_download
    if body.keep is not None:
        feed.keep = body.keep
    await session.commit()
    service.wake.set()  # klaarzetten of opruimen volgens de nieuwe keuze
    counts = await _counts(session, [feed.id])
    return feed_out(feed, counts.get(feed.id))


@router.delete("/feeds/{feed_id}", status_code=204)
async def delete_feed(
    feed_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> Response:
    feed = await _feed(session, user, feed_id)
    await service.delete_feed(session, settings, feed)
    return Response(status_code=204)


@router.post("/feeds/{feed_id}/refresh")
async def refresh_feed(feed_id: uuid.UUID, user: CurrentUser, session: Session) -> dict[str, Any]:
    feed = await _feed(session, user, feed_id)
    try:
        new = await service.refresh(session, feed, allow_lan=user.role == "admin")
    except service.PodcastError as exc:
        raise errors.fail(502, "podcast_feed", str(exc)) from exc
    if new and feed.auto_download:
        service.wake.set()
    counts = await _counts(session, [feed.id])
    return {**feed_out(feed, counts.get(feed.id)), "new": new}


@router.get("/feeds/{feed_id}/episodes")
async def feed_episodes(
    feed_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    feed = await _feed(session, user, feed_id)
    rows = (
        await session.scalars(
            select(PodcastEpisode)
            .where(PodcastEpisode.feed_id == feed.id)
            .order_by(PodcastEpisode.published_at.desc().nulls_last(), PodcastEpisode.id)
            .offset(offset)
            .limit(limit + 1)
        )
    ).all()
    counts = await _counts(session, [feed.id])
    return {
        "feed": feed_out(feed, counts.get(feed.id)),
        "items": [episode_out(ep, feed) for ep in rows[:limit]],
        "next": offset + limit if len(rows) > limit else None,
    }


@router.post("/feeds/{feed_id}/played", status_code=204)
async def feed_played(feed_id: uuid.UUID, user: CurrentUser, session: Session) -> Response:
    feed = await _feed(session, user, feed_id)
    await session.execute(
        update(PodcastEpisode)
        .where(PodcastEpisode.feed_id == feed.id, PodcastEpisode.played.is_(False))
        .values(played=True, position_s=0)
    )
    await session.commit()
    service.wake.set()
    return Response(status_code=204)


# --- afleveringen ---------------------------------------------------------------------------


@router.get("/episodes")
async def list_episodes(
    user: CurrentUser,
    session: Session,
    view: Literal["continue", "new"] = "continue",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> list[dict[str, Any]]:
    """continue: wat je begon en niet uithoorde (laatst gehoord eerst); new: de nieuwste
    afleveringen die je nog niet hoorde, over al je abonnementen."""
    query = (
        select(PodcastEpisode, PodcastFeed)
        .join(PodcastFeed, PodcastFeed.id == PodcastEpisode.feed_id)
        .where(PodcastFeed.owner_id == user.id, PodcastEpisode.played.is_(False))
    )
    if view == "continue":
        query = query.where(PodcastEpisode.position_s > 0).order_by(
            PodcastEpisode.listened_at.desc().nulls_last()
        )
    else:
        query = query.order_by(PodcastEpisode.published_at.desc().nulls_last())
    rows = (await session.execute(query.limit(limit))).all()
    return [episode_out(ep, feed) for ep, feed in rows]


@router.get("/episodes/{episode_id}")
async def get_episode(episode_id: uuid.UUID, user: CurrentUser, session: Session) -> dict:
    ep, feed = await _episode(session, user, episode_id)
    return episode_out(ep, feed)


def audio_token(settings: Settings, user_id: uuid.UUID, episode_id: uuid.UUID) -> str:
    claims = {"sub": str(user_id), "ep": str(episode_id), "typ": "podcast"}
    return _encode(settings, claims, TOKEN_MINUTES)


@router.post("/episodes/{episode_id}/play")
async def play(
    episode_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> dict[str, Any]:
    """Het adres om af te spelen, en waar je stopte (een gehoorde aflevering begint vooraan)."""
    ep, feed = await _episode(session, user, episode_id)
    return {
        **episode_out(ep, feed),
        "url": f"/api/v1/podcasts/audio/{audio_token(settings, user.id, ep.id)}",
        "position_s": 0 if ep.played else ep.position_s,
    }


class ProgressIn(BaseModel):
    position_s: int = Field(ge=0, le=100 * 3600)
    duration_s: int | None = Field(None, ge=0, le=100 * 3600)
    played: bool | None = None


def finished(position_s: int, duration_s: int | None) -> bool:
    """Telt deze plek als het einde (de laatste 30 s, of de laatste 2 %)?"""
    if not duration_s or duration_s <= 0:
        return False
    return position_s >= duration_s - max(END_MARGIN_S, duration_s * 0.02)


@router.put("/episodes/{episode_id}/progress")
async def progress(
    episode_id: uuid.UUID, body: ProgressIn, user: CurrentUser, session: Session
) -> dict[str, Any]:
    ep, feed = await _episode(session, user, episode_id)
    if body.duration_s:
        ep.duration_s = body.duration_s
    played = body.played if body.played is not None else finished(body.position_s, ep.duration_s)
    was = ep.played
    ep.played = played
    ep.position_s = 0 if played else body.position_s
    ep.listened_at = datetime.now(UTC)
    await session.commit()
    if played != was:
        service.wake.set()  # een gehoorde aflevering mag weg, de volgende klaarzetten
    return episode_out(ep, feed)


_running: set[uuid.UUID] = set()


async def _download_now(settings: Settings, episode_id: uuid.UUID, allow_lan: bool) -> None:
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.db import get_engine

    if episode_id in _running:
        return
    _running.add(episode_id)
    try:
        maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
        async with maker() as session:
            ep = await session.get(PodcastEpisode, episode_id)
            if ep is not None and not ep.file:
                await service.download_one(session, settings, ep, allow_lan=allow_lan)
    finally:
        _running.discard(episode_id)


@router.post("/episodes/{episode_id}/download", status_code=202)
async def download(
    episode_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    settings: Config,
    background: BackgroundTasks,
) -> dict[str, Any]:
    """Op de server zetten; dat gebeurt op de achtergrond (een aflevering is soms 200 MB)."""
    _no_guest(user)
    ep, feed = await _episode(session, user, episode_id)
    ep.pinned, ep.download_error = True, None
    await session.commit()
    if not ep.file:
        background.add_task(_download_now, settings, ep.id, user.role == "admin")
    return episode_out(ep, feed)


@router.delete("/episodes/{episode_id}/download")
async def remove_download(
    episode_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> dict[str, Any]:
    ep, feed = await _episode(session, user, episode_id)
    ep.pinned = False
    await asyncio.to_thread(service.remove_file, settings, ep)
    await session.commit()
    return episode_out(ep, feed)


# Koppen van de bron die mee mogen naar de speler (Range: een <audio> en ExoPlayer springen)
PASS_HEADERS = ("content-length", "content-range", "accept-ranges", "last-modified", "etag")


@router.get("/audio/{token}", response_model=None)
async def audio(
    token: str,
    session: Session,
    settings: Config,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    """Het bestand op de server (met Range), anders de audio van de bron doorgegeven: de CSP van
    de web-app (media-src 'self') laat een <audio> niet naar een ander adres gaan."""
    claims = _decode(settings, token, "podcast")
    try:
        user_id, episode_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["ep"])
    except (KeyError, ValueError) as exc:
        raise errors.fail(401, "invalid_token", "Ongeldig of verlopen token") from exc
    user = await active_user(session, user_id)
    ep, _ = await _episode(session, user, episode_id)
    mime = ep.mime if ep.mime.startswith("audio/") else "audio/mpeg"
    path = service.file_path(settings, ep)
    if path is not None and await asyncio.to_thread(path.is_file):
        await session.close()  # F1: zie files.download
        return FileResponse(
            path, media_type=mime, headers={"Cache-Control": "private, max-age=0, must-revalidate"}
        )
    if not ep.audio_url:
        raise _missing()
    audio_url = ep.audio_url
    admin = user.role == "admin"
    await session.close()  # geen databaseverbinding vasthouden terwijl de audio loopt
    try:
        client, upstream = await fetch.open_stream(
            audio_url, headers={"Range": range_header} if range_header else None, allow_lan=admin
        )
    except fetch.FetchError as exc:
        raise errors.fail(502, "podcast_feed", str(exc)) from exc

    async def close() -> None:
        await upstream.aclose()
        await client.aclose()

    if upstream.status_code not in (200, 206):
        status = upstream.status_code
        await close()
        if status == 416:
            return Response(status_code=416)
        raise errors.fail(502, "podcast_feed", f"De bron gaf {status}")
    headers = {k: upstream.headers[k] for k in PASS_HEADERS if k in upstream.headers}
    headers["Cache-Control"] = "private, no-store"
    return StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        media_type=mime,
        headers=headers,
        background=BackgroundTask(close),
    )


def cover_sig(settings: Settings, feed_id: uuid.UUID) -> str:
    """De handtekening in het adres van een hoes: een <img> stuurt geen login mee, en zo blijft
    het adres gelijk (de browser bewaart de hoes)."""
    key = settings.secret().encode()
    return hmac.new(key, f"podcast-cover:{feed_id}".encode(), hashlib.sha256).hexdigest()[:32]


def cover_url(settings: Settings, feed: PodcastFeed) -> str:
    if not feed.image:
        return ""
    return f"/api/v1/podcasts/covers/{feed.id}/{cover_sig(settings, feed.id)}"


COVER_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
COVER_MAX_BYTES = 5_000_000


@router.get("/covers/{feed_id}/{sig}", response_model=None)
async def cover(feed_id: uuid.UUID, sig: str, session: Session, settings: Config) -> Response:
    """De hoes van een podcast, één keer opgehaald en daarna van de server."""
    if not hmac.compare_digest(sig.encode(), cover_sig(settings, feed_id).encode()):
        raise _missing()
    feed = await session.get(PodcastFeed, feed_id)
    if feed is None or not feed.image:
        raise _missing()
    cache = {"Cache-Control": "private, max-age=86400"}
    folder = service.folder(settings, feed.id)
    for mime, ext in COVER_TYPES.items():
        path = folder / f"cover{ext}"
        if await asyncio.to_thread(path.is_file):
            await session.close()  # F1: zie files.download
            return FileResponse(path, media_type=mime, headers=cache)
    owner = await session.get(User, feed.owner_id)
    admin = owner is not None and owner.role == "admin"
    image = feed.image
    await session.close()
    try:
        client, upstream = await fetch.open_stream(image, allow_lan=admin)
    except fetch.FetchError as exc:
        raise _missing() from exc
    try:
        mime = (upstream.headers.get("content-type") or "").split(";")[0].strip().lower()
        if upstream.status_code != 200 or mime not in COVER_TYPES:
            raise _missing()
        data = bytearray()
        async for chunk in upstream.aiter_bytes():
            data += chunk
            if len(data) > COVER_MAX_BYTES:
                raise _missing()
    except httpx.HTTPError as exc:
        raise _missing() from exc
    finally:
        await upstream.aclose()
        await client.aclose()
    path = folder / f"cover{COVER_TYPES[mime]}"

    def store() -> None:
        folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(bytes(data))
        os.replace(tmp, path)

    try:
        await asyncio.to_thread(store)
    except OSError:
        pass  # dan de volgende keer opnieuw ophalen
    return Response(bytes(data), media_type=mime, headers=cache)


# --- OPML -----------------------------------------------------------------------------------


@router.get("/opml")
async def export_opml(user: CurrentUser, session: Session) -> Response:
    feeds = (
        await session.scalars(select(PodcastFeed).where(PodcastFeed.owner_id == user.id))
    ).all()
    body = rss.to_opml([(f.url, f.title) for f in feeds])
    return Response(
        body,
        media_type="text/x-opml",
        headers={"Content-Disposition": 'attachment; filename="podcasts.opml"'},
    )


@router.post("/opml")
async def import_opml(
    user: CurrentUser, session: Session, file: Annotated[UploadFile, File()]
) -> dict[str, Any]:
    """Elke feed uit het bestand als abonnement (wat al bestaat, blijft); per adres de uitkomst."""
    _no_guest(user)
    raw = await file.read(OPML_MAX_BYTES + 1)
    if len(raw) > OPML_MAX_BYTES:
        raise errors.fail(400, "podcast_feed", "Het bestand is te groot")
    try:
        urls = rss.opml(raw)
    except rss.FeedError as exc:
        raise errors.fail(400, "podcast_feed", str(exc)) from exc
    added, failed = 0, []
    for url, title in urls[: service.PER_USER]:
        try:
            await service.subscribe(session, user, url)
            added += 1
        except service.PodcastError as exc:
            await session.rollback()
            failed.append({"url": url, "title": title, "error": str(exc)})
    return {"added": added, "failed": failed}
