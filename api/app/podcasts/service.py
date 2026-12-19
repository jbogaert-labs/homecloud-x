"""Abonnementen bijhouden en afleveringen downloaden (plugin podcasts, docs/podcasts.md).

- `subscribe`: de feed ophalen en lezen, met al zijn afleveringen (de nieuwste MAX_EPISODES).
- `refresh`: opnieuw ophalen (met ETag/Last-Modified: een 304 kost niets) en nieuwe
  afleveringen toevoegen; een aflevering die uit de feed verdween, blijft staan.
- Automatisch downloaden (feed.auto_download): de nieuwste `keep` afleveringen die je nog niet
  hoorde, staan op de server in data_dir/podcasts/<feed-id>/<aflevering-id>.<ext>. Een
  aflevering die je zelf downloadde (pinned) blijft staan tot je hem weghaalt; een automatisch
  gedownloade die je gehoord hebt of die uit de nieuwste `keep` valt, gaat weer weg.
- `serve`: de taak van de plugin. Elke CHECK_EVERY_S kijkt ze welke feeds langer dan
  REFRESH_EVERY niet ververst zijn, en downloadt wat klaar moet staan.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import get_engine
from app.models import PodcastEpisode, PodcastFeed, User
from app.podcasts import fetch, rss

log = logging.getLogger("platform.podcasts")

DIR = "podcasts"
PER_USER = 200
MAX_EPISODES = 500
REFRESH_EVERY = timedelta(hours=1)
CHECK_EVERY_S = 600.0
DOWNLOADS_PER_ROUND = 20
KEEP_MAX = 50
AUDIO_EXT = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".oga", ".mp4", ".wav", ".flac", ".m4b"}

# Wakker maken voor een download die iemand net vroeg (de taak wacht hier anders CHECK_EVERY_S)
wake = asyncio.Event()


class PodcastError(Exception):
    """De tekst is voor de gebruiker."""


def folder(settings: Settings, feed_id: uuid.UUID) -> Path:
    from app import plugins

    return plugins.state_dir(settings, DIR) / str(feed_id)


def file_path(settings: Settings, ep: PodcastEpisode) -> Path | None:
    if not ep.file:
        return None
    return folder(settings, ep.feed_id) / ep.file


def extension(audio_url: str, mime: str) -> str:
    """De extensie voor het bestand: uit het adres, anders uit het mime-type, anders .mp3."""
    suffix = PurePosixPath(urlsplit(audio_url).path).suffix.lower()
    if suffix in AUDIO_EXT:
        return suffix
    guessed = mimetypes.guess_extension((mime or "").split(";")[0].strip()) or ""
    if guessed == ".mp2":  # audio/mpeg
        guessed = ".mp3"
    return guessed if guessed in AUDIO_EXT else ".mp3"


def _apply(feed: PodcastFeed, info: rss.Feed) -> None:
    feed.title = info.title[:300]
    feed.author = info.author[:200]
    feed.description = info.description
    feed.image = info.image[:2000]
    feed.link = info.link[:2000]


async def merge(session: AsyncSession, feed: PodcastFeed, info: rss.Feed) -> int:
    """Zet de afleveringen uit de feed erbij (op guid); werkt titels en adressen bij. Het aantal
    nieuwe afleveringen."""
    existing = {
        ep.guid: ep
        for ep in (
            await session.scalars(select(PodcastEpisode).where(PodcastEpisode.feed_id == feed.id))
        ).all()
    }
    episodes = sorted(
        info.episodes,
        key=lambda e: e.published_at or datetime.min.replace(tzinfo=UTC),
        reverse=True,
    )[:MAX_EPISODES]
    new = 0
    seen: set[str] = set()
    for e in episodes:
        if e.guid in seen:
            continue
        seen.add(e.guid)
        ep = existing.get(e.guid)
        if ep is None:
            ep = PodcastEpisode(
                feed_id=feed.id, guid=e.guid, audio_url="", position_s=0, played=False
            )
            session.add(ep)
            new += 1
        if ep.audio_url != e.audio_url[:2000]:
            ep.download_error = None  # een nieuw adres: opnieuw proberen
        ep.title = e.title[:500]
        ep.description = e.description
        ep.audio_url = e.audio_url[:2000]
        ep.mime = e.mime[:100]
        ep.size = e.size
        ep.duration_s = e.duration_s or ep.duration_s
        ep.published_at = e.published_at
        ep.image = e.image[:2000]
    return new


async def subscribe(
    session: AsyncSession, user: User, url: str, *, auto_download: bool = False, keep: int = 3
) -> PodcastFeed:
    """Een nieuw abonnement (en meteen de afleveringen). PodcastError als het niet kan."""
    try:
        url = fetch.clean_url(url)
    except fetch.FetchError as exc:
        raise PodcastError(str(exc)) from exc
    count = await session.scalar(
        select(func.count()).select_from(PodcastFeed).where(PodcastFeed.owner_id == user.id)
    )
    if (count or 0) >= PER_USER:
        raise PodcastError(f"Hooguit {PER_USER} abonnementen")
    found = await session.scalar(
        select(PodcastFeed).where(PodcastFeed.owner_id == user.id, PodcastFeed.url == url)
    )
    if found is not None:
        return found
    try:
        page = await fetch.feed(url, allow_lan=user.role == "admin")
        assert page is not None
        info = rss.parse(page.body)
    except (fetch.FetchError, rss.FeedError) as exc:
        raise PodcastError(str(exc)) from exc
    feed = PodcastFeed(
        owner_id=user.id,
        url=url[:2000],
        auto_download=auto_download,
        keep=max(1, min(KEEP_MAX, keep)),
        etag=page.etag,
        modified=page.modified,
        refreshed_at=datetime.now(UTC),
    )
    _apply(feed, info)
    session.add(feed)
    await session.flush()
    await merge(session, feed, info)
    await session.commit()
    if auto_download:
        wake.set()
    return feed


async def refresh(session: AsyncSession, feed: PodcastFeed, *, allow_lan: bool = False) -> int:
    """Haalt de feed opnieuw op; het aantal nieuwe afleveringen. Een fout komt in
    refresh_error (en als PodcastError)."""
    try:
        page = await fetch.feed(
            feed.url, allow_lan=allow_lan, etag=feed.etag, modified=feed.modified
        )
        new = 0
        if page is not None:
            info = rss.parse(page.body)
            _apply(feed, info)
            new = await merge(session, feed, info)
            feed.etag, feed.modified = page.etag, page.modified
        feed.refreshed_at, feed.refresh_error = datetime.now(UTC), None
        await session.commit()
        return new
    except (fetch.FetchError, rss.FeedError) as exc:
        feed.refreshed_at, feed.refresh_error = datetime.now(UTC), str(exc)[:300]
        await session.commit()
        raise PodcastError(str(exc)) from exc


def wanted(feed: PodcastFeed, episodes: list[PodcastEpisode]) -> set[uuid.UUID]:
    """Welke afleveringen op de server horen te staan: wat je zelf downloadde (pinned), en met
    auto_download de nieuwste `keep` die je nog niet hoorde. `episodes`: nieuwste eerst."""
    out = {ep.id for ep in episodes if ep.pinned}
    if feed.auto_download:
        fresh = [ep for ep in episodes if not ep.played]
        out |= {ep.id for ep in fresh[: max(1, feed.keep)]}
    return out


async def _newest_first(session: AsyncSession, feed_id: uuid.UUID) -> list[PodcastEpisode]:
    return list(
        (
            await session.scalars(
                select(PodcastEpisode)
                .where(PodcastEpisode.feed_id == feed_id)
                .order_by(PodcastEpisode.published_at.desc().nulls_last(), PodcastEpisode.id)
            )
        ).all()
    )


def remove_file(settings: Settings, ep: PodcastEpisode) -> None:
    path = file_path(settings, ep)
    if path is not None:
        path.unlink(missing_ok=True)
    ep.file, ep.file_size, ep.downloaded_at = None, None, None


async def download_one(
    session: AsyncSession, settings: Settings, ep: PodcastEpisode, *, allow_lan: bool = False
) -> bool:
    """Zet één aflevering op de server. False (met download_error) als het niet lukte."""
    target_dir = folder(settings, ep.feed_id)
    name = f"{ep.id}{extension(ep.audio_url, ep.mime)}"
    try:
        await asyncio.to_thread(target_dir.mkdir, parents=True, exist_ok=True)
        size, mime = await fetch.download(ep.audio_url, target_dir / name, allow_lan=allow_lan)
    except (fetch.FetchError, OSError) as exc:
        ep.download_error = str(exc)[:300] or "Downloaden mislukt"
        await session.commit()
        log.warning("podcasts: %s downloaden: %s", ep.id, exc)
        return False
    ep.file, ep.file_size, ep.downloaded_at, ep.download_error = (
        name,
        size,
        datetime.now(UTC),
        None,
    )
    if mime.startswith("audio/") and not ep.mime:
        ep.mime = mime
    await session.commit()
    return True


async def sync_feed(
    session: AsyncSession, settings: Settings, feed: PodcastFeed, budget: int, *, allow_lan: bool
) -> int:
    """Haalt weg wat niet meer hoeft en downloadt wat klaar moet staan (hooguit `budget`). Het
    aantal downloads."""
    episodes = await _newest_first(session, feed.id)
    want = wanted(feed, episodes)
    for ep in episodes:
        if ep.file and ep.id not in want:
            await asyncio.to_thread(remove_file, settings, ep)
    await session.commit()
    done = 0
    for ep in episodes:
        if done >= budget:
            break
        if ep.id in want and not ep.file and not ep.download_error:
            if await download_one(session, settings, ep, allow_lan=allow_lan):
                done += 1
    return done


async def delete_feed(session: AsyncSession, settings: Settings, feed: PodcastFeed) -> None:
    """Het abonnement weg, met zijn afleveringen en bestanden."""
    import shutil

    await asyncio.to_thread(shutil.rmtree, folder(settings, feed.id), True)
    await session.execute(delete(PodcastEpisode).where(PodcastEpisode.feed_id == feed.id))
    await session.delete(feed)
    await session.commit()


async def tick(settings: Settings) -> tuple[int, int]:
    """Eén ronde: verversen wat te oud is, dan downloaden. (nieuwe afleveringen, downloads)"""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    new = downloads = 0
    async with maker() as session:
        due = datetime.now(UTC) - REFRESH_EVERY
        rows = (
            await session.execute(
                select(PodcastFeed, User)
                .join(User, User.id == PodcastFeed.owner_id)
                .where(User.disabled_at.is_(None))
            )
        ).all()
        for feed, user in rows:
            admin = user.role == "admin"
            refreshed = feed.refreshed_at
            if refreshed is not None and refreshed.tzinfo is None:
                refreshed = refreshed.replace(tzinfo=UTC)
            if refreshed is None or refreshed < due:
                try:
                    new += await refresh(session, feed, allow_lan=admin)
                except PodcastError as exc:
                    log.info("podcasts: %s verversen: %s", feed.url, exc)
            budget = DOWNLOADS_PER_ROUND - downloads
            if budget > 0:
                downloads += await sync_feed(session, settings, feed, budget, allow_lan=admin)
    if new or downloads:
        log.info("podcasts: %d nieuwe afleveringen, %d gedownload", new, downloads)
    return new, downloads


async def serve(settings: Settings) -> None:
    """De taak van de plugin podcasts."""
    await asyncio.sleep(60)  # niet meteen bij het starten
    while True:
        wake.clear()
        try:
            await tick(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde probeert het opnieuw
            log.exception("podcasts: een ronde mislukte")
        try:
            await asyncio.wait_for(wake.wait(), CHECK_EVERY_S)
        except TimeoutError:
            pass
