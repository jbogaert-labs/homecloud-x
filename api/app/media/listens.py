"""Luisterstatistieken en slimme afspeellijsten (18-12).

**Wat een luisterbeurt is** (de regel van ListenBrainz en Last.fm): een nummer van minstens
30 s, waarvan je de helft hoorde of 4 minuten, wat het eerst komt. De speler telt zelf de tijd
dat hij echt speelde (niet de positie: vooruitspoelen telt niet) en meldt één keer per keer
afspelen: POST /api/v1/media/listens {node_id, played_ms, listened_at?}. De server kijkt het na
met de duur van de probe; wat niet telt, geeft counted=false (geen fout: de speler hoeft niets).

- Alleen een nummer in een muziekbibliotheek (item van soort track in een bibliotheek van soort
  music), dat je nu mag lezen (de regel van afspeellijsten, playlists.readable). Gesproken woord
  (luisterboeken) heeft zijn eigen voortgang en telt hier niet.
- **Dubbel** telt niet: een luisterbeurt van hetzelfde nummer, gebruiker en profiel minder dan de
  drempel (de helft of 4 min) ervoor of erna. Zo telt een tweede tabblad of een herhaalde melding
  na een netwerkfout één keer, en een nummer op herhaling wel elke keer.
- listened_at (voor wat een toestel offline speelde) mag hooguit 30 dagen terug, niet in de
  toekomst; zonder: nu min de gespeelde tijd.
- Per profiel (viewer.current): een kinderprofiel heeft zijn eigen statistieken. Alleen het
  account zelf (profiel "") gaat naar ListenBrainz (listenbrainz.py).

**De slimme lijsten** (GET /api/v1/media/smart/{kind}), alles alleen wat je nu mag lezen:
- most_played: het vaakst beluisterd (days: alleen de laatste zoveel dagen; 0 = altijd);
- forgotten ("lang niet gehoord"): minstens FORGOTTEN_MIN_PLAYS keer beluisterd, maar niet in de
  laatste FORGOTTEN_DAYS dagen; het vaakst gespeelde eerst;
- recent: nieuw toegevoegd in de muziekbibliotheken die je ziet (de laatste RECENT_DAYS dagen),
  het nieuwste eerst.

**De statistieken** (GET /api/v1/media/listens/stats?days=): aantal luisterbeurten en
luistertijd, de top van nummers, artiesten en albums, en per dag hoeveel.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.media import items as media_items
from app.media import library as media_library
from app.media import music, playlists
from app.media.types import AlbumCard, Track
from app.models import (
    MediaAlbum,
    MediaItem,
    MediaLibrary,
    MediaListen,
    MediaProbe,
    Node,
    User,
)

MIN_TRACK_MS = 30_000  # kortere nummers tellen nooit
CAP_MS = 4 * 60_000  # 4 minuten is altijd genoeg
BACKFILL_DAYS = 30  # zo ver terug mag listened_at
FORGOTTEN_DAYS = 60
FORGOTTEN_MIN_PLAYS = 2
RECENT_DAYS = 30
SMART_MAX = 200
TOP_MAX = 10
DAYS_MAX = 3650
CHUNK = 500

Kind = Literal["most_played", "forgotten", "recent"]
KINDS: tuple[Kind, ...] = ("most_played", "forgotten", "recent")


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


# --- de regels (puur) ---------------------------------------------------------------------------


def threshold_ms(duration_ms: int | None) -> int | None:
    """Hoeveel je moet horen om te tellen; None: dit nummer telt nooit (te kort)."""
    if duration_ms is None or duration_ms <= 0:
        return CAP_MS
    if duration_ms < MIN_TRACK_MS:
        return None
    return min(duration_ms // 2, CAP_MS)


def counts(played_ms: int, duration_ms: int | None) -> bool:
    """Telt dit als luisterbeurt?"""
    need = threshold_ms(duration_ms)
    return need is not None and played_ms >= need


def when(listened_at: dt.datetime | None, played_ms: int, at: dt.datetime) -> dt.datetime:
    """Het begin van het luisteren: wat de speler zegt (hooguit BACKFILL_DAYS terug, niet na nu),
    anders nu min de gespeelde tijd."""
    if listened_at is None:
        return at - dt.timedelta(milliseconds=played_ms)
    if listened_at.tzinfo is None:
        listened_at = listened_at.replace(tzinfo=dt.UTC)
    earliest = at - dt.timedelta(days=BACKFILL_DAYS)
    return min(max(listened_at, earliest), at)


def _aware(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)


# --- de contracten ------------------------------------------------------------------------------


class ListenIn(BaseModel):
    """POST /api/v1/media/listens."""

    model_config = ConfigDict(extra="forbid")

    node_id: uuid.UUID
    played_ms: Annotated[int, Field(ge=0, le=10**8)]
    listened_at: dt.datetime | None = None


class ListenOut(BaseModel):
    counted: bool
    # Waarom niet: short (te kort beluisterd), duplicate (net al geteld), not_music
    reason: Literal["short", "duplicate", "not_music"] | None = None


class SmartTrack(BaseModel):
    track: Track
    album: str | None = None
    cover: str | None = None
    plays: int = 0
    last_played: dt.datetime | None = None


class SmartList(BaseModel):
    """GET /api/v1/media/smart/{kind}."""

    kind: Kind
    items: list[SmartTrack] = Field(default_factory=list)


class TopArtist(BaseModel):
    key: str  # zoals /artists/{key}
    name: str
    plays: int


class TopAlbum(BaseModel):
    album: AlbumCard
    plays: int


class DayCount(BaseModel):
    day: dt.date
    plays: int


class ListenStats(BaseModel):
    """GET /api/v1/media/listens/stats?days=."""

    days: int
    plays: int = 0
    listened_ms: int = 0
    tracks: int = 0
    artists: int = 0
    top_tracks: list[SmartTrack] = Field(default_factory=list)
    top_artists: list[TopArtist] = Field(default_factory=list)
    top_albums: list[TopAlbum] = Field(default_factory=list)
    per_day: list[DayCount] = Field(default_factory=list)


# --- melden -------------------------------------------------------------------------------------


async def _music_track(session: AsyncSession, node_id: uuid.UUID) -> tuple[bool, int | None]:
    """(is een nummer in een muziekbibliotheek, de duur van de probe)."""
    row = (
        await session.execute(
            select(MediaLibrary.kind, MediaItem.kind, MediaProbe.duration_ms)
            .select_from(Node)
            .join(MediaItem, MediaItem.node_id == Node.id)
            .join(MediaLibrary, MediaLibrary.id == MediaItem.library_id)
            .outerjoin(MediaProbe, MediaProbe.blob_sha == Node.blob_id)
            .where(Node.id == node_id)
        )
    ).first()
    if row is None:
        return False, None
    lib_kind, item_kind, duration = row
    return lib_kind == "music" and item_kind == "track", duration


async def record(
    session: AsyncSession,
    user: User,
    profile: str,
    body: ListenIn,
    *,
    scrobble: bool = False,
    at: dt.datetime | None = None,
) -> ListenOut:
    """Een luisterbeurt bewaren als hij telt (de aanroeper commit). 404 als je het bestand niet
    mag lezen. scrobble: ook klaarzetten voor ListenBrainz (lb = wait)."""
    if body.node_id not in await playlists.readable(session, user, [body.node_id]):
        raise playlists.not_found()
    is_music, duration = await _music_track(session, body.node_id)
    if not is_music:
        return ListenOut(counted=False, reason="not_music")
    played = body.played_ms if not duration else min(body.played_ms, duration)
    if not counts(played, duration):
        return ListenOut(counted=False, reason="short")
    t = at or now()
    start = when(body.listened_at, played, t)
    gap = dt.timedelta(milliseconds=threshold_ms(duration) or CAP_MS)
    twin = await session.scalar(
        select(MediaListen.id)
        .where(
            MediaListen.user_id == user.id,
            MediaListen.profile == profile,
            MediaListen.node_id == body.node_id,
            MediaListen.listened_at > start - gap,
            MediaListen.listened_at < start + gap,
        )
        .limit(1)
    )
    if twin is not None:
        return ListenOut(counted=False, reason="duplicate")
    session.add(
        MediaListen(
            user_id=user.id,
            profile=profile,
            node_id=body.node_id,
            listened_at=start,
            played_ms=played,
            lb="wait" if scrobble else None,
        )
    )
    return ListenOut(counted=True)


async def forget(session: AsyncSession, user: User, profile: str) -> int:
    """De hele luistergeschiedenis van dit profiel weg (de aanroeper commit)."""
    result = await session.execute(
        delete(MediaListen).where(MediaListen.user_id == user.id, MediaListen.profile == profile)
    )
    return int(getattr(result, "rowcount", 0) or 0)


# --- lezen --------------------------------------------------------------------------------------


def _chunks[T](items: Sequence[T], size: int = CHUNK) -> Iterable[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _since(days: int, at: dt.datetime) -> dt.datetime | None:
    return at - dt.timedelta(days=days) if days > 0 else None


async def _album_cards(
    reader: media_items.Reader, album_ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, AlbumCard]:
    ids = [a for a in dict.fromkeys(album_ids) if a is not None]
    albums: list[MediaAlbum] = []
    for chunk in _chunks(ids):
        albums += (
            await reader.session.scalars(select(MediaAlbum).where(MediaAlbum.id.in_(chunk)))
        ).all()
    cards = await music.cards(reader, [(a, a.track_count, a.duration_ms) for a in albums])
    return {c.id: c for c in cards}


async def _smart_tracks(
    reader: media_items.Reader,
    rows: Sequence[tuple[uuid.UUID, int, dt.datetime | None]],
    limit: int,
) -> list[SmartTrack]:
    """(node, plays, last) → SmartTrack in dezelfde volgorde, alleen wat je nu mag lezen."""
    session = reader.session
    ok = await playlists.readable(session, reader.user, [n for n, _, _ in rows])
    shown = [r for r in rows if r[0] in ok][:limit]
    found = await playlists.tracks(session, [n for n, _, _ in shown])
    cards = await _album_cards(reader, (t.album_id for t in found.values()))
    out = []
    for node_id, plays, last in shown:
        track = found.get(node_id)
        if track is None:
            continue
        card = cards.get(track.album_id) if track.album_id else None
        out.append(
            SmartTrack(
                track=track,
                album=card.title if card else None,
                cover=card.cover if card else None,
                plays=plays,
                last_played=_aware(last) if last is not None else None,
            )
        )
    return out


def _mine(user: User, profile: str):
    return and_(MediaListen.user_id == user.id, MediaListen.profile == profile)


async def _play_counts(
    session: AsyncSession, user: User, profile: str, node_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, dt.datetime]]:
    out: dict[uuid.UUID, tuple[int, dt.datetime]] = {}
    for chunk in _chunks(list(node_ids)):
        rows = await session.execute(
            select(MediaListen.node_id, func.count(), func.max(MediaListen.listened_at))
            .where(_mine(user, profile), MediaListen.node_id.in_(chunk))
            .group_by(MediaListen.node_id)
        )
        for node_id, plays, last in rows:
            out[node_id] = (int(plays), last)
    return out


async def smart(
    reader: media_items.Reader,
    profile: str,
    kind: Kind,
    *,
    limit: int = 100,
    days: int = 0,
    at: dt.datetime | None = None,
) -> SmartList:
    session, user = reader.session, reader.user
    t = at or now()
    limit = max(1, min(limit, SMART_MAX))
    # Ruim vragen: wat je niet meer mag lezen, valt er daarna uit
    wanted = min(limit * 3, SMART_MAX * 3)
    rows: list[tuple[uuid.UUID, int, dt.datetime | None]] = []
    if kind in ("most_played", "forgotten"):
        last = func.max(MediaListen.listened_at)
        plays = func.count()
        q = select(MediaListen.node_id, plays, last).where(_mine(user, profile))
        if kind == "most_played":
            since = _since(days, t)
            if since is not None:
                q = q.where(MediaListen.listened_at >= since)
            q = q.group_by(MediaListen.node_id).order_by(plays.desc(), last.desc())
        else:
            q = (
                q.group_by(MediaListen.node_id)
                .having(plays >= FORGOTTEN_MIN_PLAYS)
                .having(last < t - dt.timedelta(days=FORGOTTEN_DAYS))
                .order_by(plays.desc(), last.asc())
            )
        rows = [(n, int(p), lp) for n, p, lp in (await session.execute(q.limit(wanted))).all()]
    else:
        libs = [
            s.library.id
            for s in await media_library.seen(session, user)
            if s.library.kind == "music"
        ]
        if libs:
            found = await session.execute(
                select(MediaItem.node_id)
                .where(
                    MediaItem.library_id.in_(libs),
                    MediaItem.present.is_(True),
                    MediaItem.kind == "track",
                    MediaItem.added_at >= t - dt.timedelta(days=days or RECENT_DAYS),
                )
                .order_by(MediaItem.added_at.desc(), MediaItem.node_id)
                .limit(wanted)
            )
            ids = list(found.scalars().all())
            heard = await _play_counts(session, user, profile, ids)
            rows = [(n, *heard.get(n, (0, None))) for n in ids]
    return SmartList(kind=kind, items=await _smart_tracks(reader, rows, limit))


async def stats(
    reader: media_items.Reader, profile: str, days: int = 30, *, at: dt.datetime | None = None
) -> ListenStats:
    session, user = reader.session, reader.user
    t = at or now()
    days = max(0, min(days, DAYS_MAX))
    since = _since(days, t)
    q = select(MediaListen.node_id, MediaListen.listened_at, MediaListen.played_ms).where(
        _mine(user, profile)
    )
    if since is not None:
        q = q.where(MediaListen.listened_at >= since)
    listens = (await session.execute(q)).all()
    out = ListenStats(days=days)
    if not listens:
        return out
    ok = await playlists.readable(session, user, {n for n, _, _ in listens})
    listens = [row for row in listens if row[0] in ok]
    if not listens:
        return out
    by_node: Counter[uuid.UUID] = Counter()
    last: dict[uuid.UUID, dt.datetime] = {}
    per_day: Counter[dt.date] = Counter()
    for node_id, listened_at, played in listens:
        by_node[node_id] += 1
        when_ = _aware(listened_at)
        if node_id not in last or when_ > last[node_id]:
            last[node_id] = when_
        per_day[when_.date()] += 1
        out.listened_ms += max(0, int(played or 0))
    out.plays = len(listens)
    out.tracks = len(by_node)
    found = await playlists.tracks(session, list(by_node))
    artists: Counter[str] = Counter()
    names: dict[str, str] = {}
    albums: Counter[uuid.UUID] = Counter()
    for node_id, n in by_node.items():
        track = found.get(node_id)
        if track is None:
            continue
        if track.artist:
            name = music.without_guests(track.artist)
            key = music.artist_key(name)
            artists[key] += n
            names.setdefault(key, name)
        if track.album_id:
            albums[track.album_id] += n
    out.artists = len(artists)
    out.top_artists = [
        TopArtist(key=k, name=names[k], plays=n) for k, n in artists.most_common(TOP_MAX)
    ]
    top_albums = albums.most_common(TOP_MAX)
    cards = await _album_cards(reader, (a for a, _ in top_albums))
    out.top_albums = [TopAlbum(album=cards[a], plays=n) for a, n in top_albums if a in cards]
    ranked = sorted(by_node.items(), key=lambda kv: (-kv[1], -last[kv[0]].timestamp()))
    out.top_tracks = await _smart_tracks(
        reader, [(n, c, last[n]) for n, c in ranked[:TOP_MAX]], TOP_MAX
    )
    out.per_day = [DayCount(day=d, plays=n) for d, n in sorted(per_day.items())]
    return out
