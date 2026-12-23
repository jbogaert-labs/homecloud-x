"""Muziek zoals Plexamp (19-12): sterren op nummers, albums en artiesten, en radio.

- Sterren (`media_rating`, migratie 0070): 1-5 per gebruiker en profiel; 0 haalt ze weg. Vijf
  sterren is ook het hartje (favoriet).
- Radio: een eindeloze-achtige rij van RADIO_SIZE nummers uit je eigen muziekbibliotheken.
  - artiest: zijn nummers, en nummers van artiesten met dezelfde genres (tag GENRE);
  - nummer: dezelfde artiest en hetzelfde genre als dat nummer, dat nummer eerst;
  - bibliotheek: alles door elkaar, met je favorieten en wat je vaak hoort wat vaker;
  - favorieten: wat je 4 of 5 sterren gaf (nummers, en de nummers van albums en artiesten).
  Nummers met 1 ster komen nooit in een radio. Hooguit twee nummers van dezelfde artiest na
  elkaar. Er komt niets van buiten (geen dienst, geen sleutel nodig).
"""

from __future__ import annotations

import random
import uuid
from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app import errors
from app.media import library as media_library
from app.media import listens, music
from app.models import MediaAlbum, MediaItem, MediaListen, MediaProbe, MediaRating, Node

RatingKind = Literal["track", "album", "artist"]
RadioMode = Literal["artist", "track", "library", "favorites"]
RADIO_SIZE = 50
POOL_MAX = 4000
LOOKUP_MAX = 2000
GENRE_KEYS = ("genre", "tcon")


class RatingIn(BaseModel):
    stars: int = Field(ge=0, le=5)


class RatingLookup(BaseModel):
    kind: RatingKind
    targets: list[str] = Field(default_factory=list, max_length=LOOKUP_MAX)


class Radio(BaseModel):
    """GET /api/v1/media/radio: de nummers op volgorde (zoals een slimme lijst)."""

    mode: RadioMode
    title: str
    items: list[listens.SmartTrack] = Field(default_factory=list)


# --- sterren ------------------------------------------------------------------------------------


def _who(reader: Any) -> tuple[uuid.UUID, str]:
    return reader.user.id, reader.profile


def _clean_target(kind: str, target: str) -> str:
    target = target.strip()
    if kind in ("track", "album"):
        try:
            return str(uuid.UUID(target))
        except ValueError:
            raise errors.fail(404, "not_found", "Niet gevonden") from None
    if not target or len(target) > 255:
        raise errors.fail(404, "not_found", "Niet gevonden")
    return target


async def set_rating(reader: Any, kind: str, target: str, stars: int) -> int:
    user, profile = _who(reader)
    session = reader.session
    target = _clean_target(kind, target)
    if kind == "track":
        ok = await music_track_visible(reader, uuid.UUID(target))
        if not ok:
            raise errors.fail(404, "not_found", "Niet gevonden")
    elif kind == "album":
        album = await session.get(MediaAlbum, uuid.UUID(target))
        if album is None:
            raise errors.fail(404, "not_found", "Niet gevonden")
        await media_library.get_seen(session, reader.user, album.library_id)
    await session.execute(
        delete(MediaRating).where(
            MediaRating.user_id == user,
            MediaRating.profile == profile,
            MediaRating.kind == kind,
            MediaRating.target == target,
        )
    )
    if stars > 0:
        session.add(
            MediaRating(user_id=user, profile=profile, kind=kind, target=target, stars=stars)
        )
    await session.commit()
    return stars


async def music_track_visible(reader: Any, node_id: uuid.UUID) -> bool:
    item = await reader.session.get(MediaItem, node_id)
    if item is None or item.kind != "track" or not item.present:
        return False
    return bool(await reader.visible([item]))


async def ratings(reader: Any, kind: str, targets: list[str]) -> dict[str, int]:
    user, profile = _who(reader)
    wanted = list(dict.fromkeys(t.strip() for t in targets if t and len(t) <= 255))
    out: dict[str, int] = {}
    for start in range(0, len(wanted), 500):
        rows = await reader.session.execute(
            select(MediaRating.target, MediaRating.stars).where(
                MediaRating.user_id == user,
                MediaRating.profile == profile,
                MediaRating.kind == kind,
                MediaRating.target.in_(wanted[start : start + 500]),
            )
        )
        out.update({t: int(s) for t, s in rows})
    return out


async def _all_ratings(reader: Any) -> dict[tuple[str, str], int]:
    user, profile = _who(reader)
    rows = await reader.session.execute(
        select(MediaRating.kind, MediaRating.target, MediaRating.stars).where(
            MediaRating.user_id == user, MediaRating.profile == profile
        )
    )
    return {(k, t): int(s) for k, t, s in rows}


# --- radio --------------------------------------------------------------------------------------


def genres_of(tags: Any) -> set[str]:
    """De genres uit de tags ("Rock; Indie", "Rock/Pop" of "Rock, Pop"), genormaliseerd."""
    raw = music.tag(tags, GENRE_KEYS) if isinstance(tags, dict) else None
    if not raw:
        return set()
    parts = [p.strip() for p in raw.replace("/", ";").replace(",", ";").split(";")]
    return {music.norm(p) for p in parts if p and len(p) <= 60} - {""}


class _Track:
    __slots__ = ("node_id", "artist", "album_id", "genres")

    def __init__(self, node_id: uuid.UUID, artist: str, album_id: uuid.UUID | None, genres: set):
        self.node_id = node_id
        self.artist = artist
        self.album_id = album_id
        self.genres = genres


async def _pool(reader: Any) -> list[_Track]:
    """De nummers in de muziekbibliotheken die de vrager ziet (hooguit POOL_MAX, willekeurig)."""
    session = reader.session
    libraries = [s.library.id for s in await media_library.seen(session, reader.user)
                 if s.library.kind == "music"]  # fmt: skip
    if not libraries:
        return []
    rows = await session.execute(
        select(MediaItem.node_id, MediaItem.artist, MediaItem.album_id, MediaProbe.tags)
        .join(Node, Node.id == MediaItem.node_id)
        .outerjoin(MediaProbe, MediaProbe.blob_sha == Node.blob_id)
        .where(
            MediaItem.library_id.in_(libraries),
            MediaItem.present.is_(True),
            MediaItem.kind == "track",
        )
        .order_by(func.random())
        .limit(POOL_MAX)
    )
    out = []
    for node_id, artist, album_id, tags in rows:
        name = music.tag(tags, music.ARTIST) if isinstance(tags, dict) else None
        name = name or artist or ""
        out.append(_Track(node_id, music.artist_key(music.without_guests(name)) if name else "",
                          album_id, genres_of(tags)))  # fmt: skip
    return out


async def _album_artists(reader: Any, album_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    out: dict[uuid.UUID, str] = {}
    ids = list(album_ids)
    for start in range(0, len(ids), 500):
        rows = await reader.session.execute(
            select(MediaAlbum.id, MediaAlbum.album_artist).where(
                MediaAlbum.id.in_(ids[start : start + 500])
            )
        )
        out.update({a: music.artist_key(n) for a, n in rows if n})
    return out


async def _plays(reader: Any) -> Counter[uuid.UUID]:
    user, profile = _who(reader)
    rows = await reader.session.execute(
        select(MediaListen.node_id, func.count())
        .where(MediaListen.user_id == user, MediaListen.profile == profile)
        .group_by(MediaListen.node_id)
    )
    return Counter({n: int(c) for n, c in rows})


def spread(ordered: list[_Track], size: int, max_run: int = 2) -> list[_Track]:
    """Hooguit max_run nummers van dezelfde artiest na elkaar; wat niet past, schuift op."""
    out: list[_Track] = []
    waiting: list[_Track] = []
    for t in ordered:
        if len(out) >= size:
            break
        run = out[-max_run:]
        if len(run) == max_run and all(x.artist == t.artist for x in run) and t.artist:
            waiting.append(t)
            continue
        out.append(t)
        for w in list(waiting):
            run = out[-max_run:]
            if not (len(run) == max_run and all(x.artist == w.artist for x in run)):
                out.append(w)
                waiting.remove(w)
    return (out + waiting)[:size]


async def radio(
    reader: Any,
    mode: RadioMode,
    seed: str | None,
    *,
    size: int = RADIO_SIZE,
    rng: random.Random | None = None,
) -> Radio:
    rng = rng or random.Random()
    pool = await _pool(reader)
    rated = await _all_ratings(reader)
    album_artist = await _album_artists(reader, {t.album_id for t in pool if t.album_id})
    for t in pool:
        if not t.artist and t.album_id in album_artist:
            t.artist = album_artist[t.album_id]

    def stars(t: _Track) -> int:
        own = rated.get(("track", str(t.node_id)))
        if own:
            return own
        for key in (("album", str(t.album_id)), ("artist", t.artist)):
            if key in rated:
                return rated[key]
        return 0

    pool = [t for t in pool if stars(t) != 1]
    title = ""
    first: _Track | None = None
    weights: dict[uuid.UUID, float] = {}
    if mode == "artist":
        key = (seed or "").strip()
        own = [t for t in pool if t.artist == key or album_artist.get(t.album_id) == key]
        if not own:
            raise errors.fail(404, "not_found", "Niet gevonden")
        genre_count: Counter[str] = Counter(g for t in own for g in t.genres)
        top = {g for g, _ in genre_count.most_common(3)}
        mine = {t.node_id for t in own}
        for t in pool:
            if t.node_id in mine:
                weights[t.node_id] = 3.0
            elif t.genres & top:
                weights[t.node_id] = 1.0 + len(t.genres & top) * 0.5
        title = seed or ""
    elif mode == "track":
        try:
            node = uuid.UUID(seed or "")
        except ValueError:
            raise errors.fail(404, "not_found", "Niet gevonden") from None
        first = next((t for t in pool if t.node_id == node), None)
        if first is None:
            item = await reader.session.get(MediaItem, node)
            if item is None or not await music_track_visible(reader, node):
                raise errors.fail(404, "not_found", "Niet gevonden")
            first = _Track(node, music.artist_key(item.artist or ""), item.album_id, set())
        for t in pool:
            if t.node_id == first.node_id:
                continue
            score = 0.0
            if first.genres and t.genres & first.genres:
                score += 1.0 + len(t.genres & first.genres) * 0.5
            if t.artist and t.artist == first.artist:
                score += 1.5
            if score:
                weights[t.node_id] = score
        title = seed or ""
    elif mode == "favorites":
        for t in pool:
            s = stars(t)
            if s >= 4:
                weights[t.node_id] = 1.0 + (s - 4)
    else:
        plays = await _plays(reader)
        for t in pool:
            weights[t.node_id] = 1.0 + min(plays.get(t.node_id, 0), 20) / 10 + stars(t) / 2.5
    # Gewogen trekken zonder terugleggen (Efraimidis-Spirakis): hoog gewicht vaker vooraan
    keyed = [(rng.random() ** (1.0 / w), t) for t in pool if (w := weights.get(t.node_id))]
    keyed.sort(key=lambda x: -x[0])
    ordered = [t for _, t in keyed]
    if first is not None:
        ordered = [first, *ordered]
    picked = spread(ordered, size * 2)
    rows = [(t.node_id, 0, None) for t in picked]
    items = await listens._smart_tracks(reader, rows, size)
    return Radio(mode=mode, title=title, items=items)
