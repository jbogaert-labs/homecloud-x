"""Watch statistics (plugin `kijkstatistieken`, docs/kijkstatistieken.md), like Tautulli: every
time someone plays a film, episode or video becomes a row in `play_log`, with the device, how it
was played (directly or transcoded) and how long it really ran.

The task looks at the open media sessions of this process every SAMPLE_S and compares the watch
progress with the previous round. Nothing in the players has to change, and with the plugin off
nothing is kept. A change of quality or a short interruption makes a new session but stays the
same play: a play goes on when the same viewer opens the same file again within GAP."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import notify
from app.config import Settings
from app.db import get_engine
from app.media import progress, sessions
from app.models import MediaItem, MediaProfile, MediaShow, Node, PlaybackState, PlayLog, User, now

log = logging.getLogger("platform.kijkstatistieken")
PLUGIN = "kijkstatistieken"
SAMPLE_S = 10.0
SAVE_S = 30.0  # a running play is saved this often
MIN_MS = 30_000  # shorter is not a play (a wrong click)
GAP = timedelta(minutes=10)
CLEAN_S = 3600.0
RANK = {"direct": 0, "remux": 1, "transcode": 2}


class Key(NamedTuple):
    user_id: uuid.UUID
    profile: str
    node_id: uuid.UUID
    public: bool


class At(NamedTuple):
    """Where a viewer is in a file, from the watch progress."""

    position_ms: int
    duration_ms: int
    watched: bool
    updated_at: datetime


@dataclass
class Play:
    key: Key
    row: uuid.UUID | None  # None: still too short to keep
    started_at: datetime
    ended_at: datetime
    position_ms: int
    played_ms: int = 0
    duration_ms: int = 0
    watched: bool = False
    mode: str = ""
    reasons: str = ""
    source: str = ""
    client: str = ""
    ip: str = ""
    title: str = ""
    dirty: bool = True
    saved: float = 0.0


def options() -> dict[str, Any]:
    from app import plugins

    return plugins.options_of(plugins.current(), PLUGIN)


def aware(at: datetime) -> datetime:
    return progress.aware(at) or at


def source_of(probe: Any, audio_index: int | None) -> str:
    """ "matroska · hevc 2160p HDR10 · eac3" """
    if probe is None:
        return ""
    video = probe.video()
    audio = next((s for s in probe.streams if s.index == audio_index), None)
    parts = [probe.container or ""]
    if video is not None:
        size = f"{video.height}p" if video.height else ""
        hdr = "" if video.hdr == "none" else str(video.hdr).upper()
        parts.append(" ".join(x for x in (video.codec or "", size, hdr) if x))
    if audio is not None:
        parts.append(audio.codec or "")
    return " · ".join(x for x in parts if x)[:120]


def client_of(s: sessions.Session) -> str:
    client = s.profile.client if s.profile is not None else None
    if client is None:
        return ""
    return (client.name or client.kind)[:80]


class Recorder:
    """The plays that are going on in this process."""

    def __init__(self, maker: async_sessionmaker[AsyncSession]) -> None:
        self.maker = maker
        self.plays: dict[Key, Play] = {}

    async def round(self, at: datetime | None = None) -> None:
        at = at or now()
        open_now: dict[Key, sessions.Session] = {}
        for s in sessions.table().open():
            if s.node_id is not None and not s.loadtest and s.plan.mode in RANK:
                # The newest one of a viewer and file counts (after a change of quality)
                key = Key(s.user_id, s.viewer_profile, s.node_id, s.public)
                if key not in open_now or s.born >= open_now[key].born:
                    open_now[key] = s
        if not open_now and not self.plays:
            return
        where = await self._where(open_now.keys() | self.plays.keys())
        for key, s in open_now.items():
            play = self.plays.get(key)
            if play is None:
                play = self.plays[key] = await self._begin(key, s)
            self._follow(play, s, where.get(key), at)
        for key, play in list(self.plays.items()):
            s = open_now.get(key)
            if s is None:
                self._follow(play, None, where.get(key), at)
            over = s is None or at - play.ended_at > GAP
            if play.played_ms < MIN_MS:
                if over:
                    del self.plays[key]
                continue
            if play.row is None:
                await self._create(play)
            elif play.dirty and (over or time.monotonic() - play.saved >= SAVE_S):
                await self._save(play)
            if over:
                del self.plays[key]
                await self._stopped(play)

    async def _where(self, keys: Iterable[Key]) -> dict[Key, At]:
        found: dict[Key, At] = {}
        missing = []
        live = progress.current()
        for key in keys:
            if key.public:
                continue  # a public link keeps no progress
            entries = live.entries.get(progress.Who(key.user_id, key.profile), {}) if live else {}
            if (e := entries.get(key.node_id)) is not None:
                found[key] = At(e.position_ms, e.duration_ms, e.watched, aware(e.updated_at))
            else:
                missing.append(key)
        if missing:
            # The progress may arrive at another node of the cluster
            async with self.maker() as session:
                for key in missing:
                    r = await session.get(PlaybackState, (key.user_id, key.profile, key.node_id))
                    if r is not None:
                        found[key] = At(
                            r.position_ms, r.duration_ms, r.watched, aware(r.updated_at)
                        )
        return found

    async def _begin(self, key: Key, s: sessions.Session) -> Play:
        async with self.maker() as session:
            row = await session.scalar(
                select(PlayLog)
                .where(
                    PlayLog.user_id == key.user_id,
                    PlayLog.profile == key.profile,
                    PlayLog.node_id == key.node_id,
                    PlayLog.public == key.public,
                    PlayLog.ended_at >= s.created_at - GAP,
                )
                .order_by(PlayLog.ended_at.desc())
                .limit(1)
            )
        if row is None:
            return Play(key, None, s.created_at, s.created_at, s.start_ms)
        return Play(
            key,
            row.id,
            aware(row.started_at),
            aware(row.ended_at),
            row.position_ms,
            played_ms=row.played_ms,
            duration_ms=row.duration_ms,
            watched=row.watched,
            mode=row.mode,
            reasons=row.reasons,
            title=row.title,
        )

    def _follow(self, play: Play, s: sessions.Session | None, at: At | None, now_: datetime):
        if s is not None:
            # The heaviest way of playing counts, with its reasons
            if RANK[s.plan.mode] >= RANK.get(play.mode, -1):
                play.mode = s.plan.mode
                play.reasons = ", ".join(s.plan.reasons)[:200]
            play.client = client_of(s) or play.client
            play.ip = s.ip or play.ip
            play.source = source_of(s.probe, s.audio_index) or play.source
            if not play.duration_ms and s.probe is not None:
                play.duration_ms = s.probe.duration_ms or 0
        if play.key.public:
            # No progress: count the time in which the player kept asking for more
            seen = min(aware(s.last_seen), now_) if s is not None else play.ended_at
            if seen > play.ended_at:
                play.played_ms += int((seen - play.ended_at).total_seconds() * 1000)
                play.ended_at, play.dirty = seen, True
            return
        if at is None or at.updated_at <= play.ended_at or at.updated_at < play.started_at:
            return
        position = at.duration_ms if at.watched and not at.position_ms else at.position_ms
        passed = (at.updated_at - play.ended_at).total_seconds() * 1000
        # A jump forward does not count as watched; twice the speed does
        moved = position - play.position_ms
        play.played_ms += int(max(0, min(moved, passed * 2 + 5000 if moved > passed else moved)))
        play.position_ms = position
        play.duration_ms = at.duration_ms or play.duration_ms
        play.watched = play.watched or at.watched
        play.ended_at, play.dirty = at.updated_at, True

    async def _create(self, play: Play) -> None:
        async with self.maker() as session:
            node = await session.get(Node, play.key.node_id)
            if node is None:
                return
            item = await session.scalar(
                select(MediaItem).where(MediaItem.node_id == node.id).limit(1)
            )
            title, show, kind = node.name, "", "video"
            if item is not None:
                title, kind = item.title, item.kind
                if item.show_id is not None:
                    found = await session.get(MediaShow, item.show_id)
                    show = found.title if found is not None else ""
                if item.season is not None and item.episode is not None:
                    title = f"S{item.season:02d}E{item.episode:02d} {title}".strip()
            keep_ip = bool(options().get("bewaar_ip", True))
            row = PlayLog(
                id=uuid.uuid4(),
                user_id=play.key.user_id,
                profile=play.key.profile,
                node_id=node.id,
                public=play.key.public,
                kind=kind,
                title=title[:500],
                show=show[:500],
                started_at=play.started_at,
                source=play.source,
                client=play.client,
                ip=play.ip[:64] if keep_ip else "",
                told=True,
            )
            self._fill(row, play)
            session.add(row)
            await session.commit()
            play.row, play.title = row.id, f"{show} {title}".strip()
            play.dirty, play.saved = False, time.monotonic()
            await self._tell(session, play, "start")

    @staticmethod
    def _fill(row: PlayLog, play: Play) -> None:
        row.ended_at = play.ended_at
        row.played_ms = play.played_ms
        row.position_ms = play.position_ms
        row.duration_ms = play.duration_ms
        row.watched = play.watched
        row.mode = play.mode
        row.reasons = play.reasons

    async def _save(self, play: Play) -> None:
        async with self.maker() as session:
            row = await session.get(PlayLog, play.row)
            if row is not None:  # an administrator may have deleted it
                self._fill(row, play)
                await session.commit()
        play.dirty, play.saved = False, time.monotonic()

    async def _stopped(self, play: Play) -> None:
        if options().get("melding_stop"):
            async with self.maker() as session:
                await self._tell(session, play, "stop")

    async def _tell(self, session: AsyncSession, play: Play, what: str) -> None:
        if not options().get("melding_start" if what == "start" else "melding_stop"):
            return
        user = await session.get(User, play.key.user_id)
        if user is None:
            return
        admins = await session.scalars(
            select(User.id).where(
                User.role == "admin", User.disabled_at.is_(None), User.id != user.id
            )
        )
        params = {
            "state": what,
            "who": user.display_name,
            "title": play.title,
            "client": play.client,
            "mode": play.mode,
        }
        await notify.add(session, admins.all(), "playback", params, "/kijkstatistieken")


async def clean(maker: async_sessionmaker[AsyncSession], days: int) -> None:
    if days <= 0:
        return
    async with maker() as session:
        await session.execute(
            delete(PlayLog).where(PlayLog.started_at < now() - timedelta(days=days))
        )
        await session.commit()


async def forget_ips(session: AsyncSession) -> None:
    """The option was switched off: the addresses that are already there go too."""
    await session.execute(update(PlayLog).where(PlayLog.ip != "").values(ip=""))
    await session.commit()


async def profile_names(session: AsyncSession) -> dict[tuple[uuid.UUID, str], str]:
    rows = await session.scalars(select(MediaProfile).where(MediaProfile.id != ""))
    return {(p.user_id, str(p.id)): p.name for p in rows}


async def loop(settings: Settings) -> None:
    """The task of the plugin."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    recorder = Recorder(maker)
    cleaned = 0.0
    while True:
        try:
            await recorder.round()
            if time.monotonic() - cleaned > CLEAN_S or not cleaned:
                cleaned = time.monotonic()
                await clean(maker, int(options().get("bewaar_dagen") or 0))
                if not options().get("bewaar_ip", True):
                    async with maker() as session:
                        await forget_ips(session)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - try again next round
            log.exception("kijkstatistieken: round failed")
        await asyncio.sleep(SAMPLE_S)
