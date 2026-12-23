"""Muziek zoeken op tekst: nummers, albums en artiesten (19-12, voor "speel X op HomeCloud-X" in
Android Auto en de Assistent).

GET /api/v1/media/music/search?q=&limit= (routers/media_music.py) zoekt in alle
muziekbibliotheken die de vrager ziet:

- nummers waarvan de titel of de artiest het stuk tekst bevat (MediaItem, zoals de scanner ze
  vond), alleen wat je nu mag lezen (listens._smart_tracks, net als de slimme lijsten);
- albums waarvan de titel of de albumartiest het bevat (zoals ?q= bij de albums);
- artiesten: de albumartiesten van die albums waarvan de naam het bevat.

Een exacte titel (hoofdletters maken niet uit) komt eerst, dan wat met de tekst begint.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, or_, select

from app.media import items as media_items
from app.media import library as media_library
from app.media import music
from app.media.listens import SmartTrack, _smart_tracks
from app.media.types import AlbumCard, Artist
from app.models import MediaAlbum, MediaItem, MediaProbe, Node

MAX_LIMIT = 50
# Hoeveel kandidaten we ophalen voor we de leesrechten controleren
CANDIDATES = 500


class MusicSearch(BaseModel):
    q: str
    tracks: list[SmartTrack] = Field(default_factory=list)
    albums: list[AlbumCard] = Field(default_factory=list)
    artists: list[Artist] = Field(default_factory=list)


def _rank(text: str, q: str) -> int:
    """0 = precies, 1 = begint ermee, 2 = bevat het (of geen tekst)."""
    a, b = music.norm(text or ""), music.norm(q)
    if a == b:
        return 0
    return 1 if a.startswith(b) else 2


async def search(reader: media_items.Reader, q: str, limit: int = 20) -> MusicSearch:
    text = q.strip()
    limit = max(1, min(limit, MAX_LIMIT))
    out = MusicSearch(q=text)
    if not text:
        return out
    libraries = [
        s.library for s in await media_library.seen(reader.session, reader.user)
        if s.library.kind == "music"
    ]  # fmt: skip
    if not libraries:
        return out
    library_ids = [lib.id for lib in libraries]
    pattern = media_items.title_pattern(text)

    # De titel en artiest uit de tags (zoals track_of) gaan voor op wat de scanner uit de
    # bestandsnaam haalde: eerst grof in SQL (ook de tags als tekst), dan precies in Python
    rows = (
        await reader.session.execute(
            select(MediaItem, MediaProbe.tags)
            .join(Node, Node.id == MediaItem.node_id)
            .outerjoin(MediaProbe, MediaProbe.blob_sha == Node.blob_id)
            .where(
                MediaItem.library_id.in_(library_ids),
                MediaItem.present.is_(True),
                MediaItem.kind == "track",
                Node.deleted_at.is_(None),
                or_(
                    MediaItem.title.ilike(pattern, escape="\\"),
                    MediaItem.artist.ilike(pattern, escape="\\"),
                    cast(MediaProbe.tags, Text).ilike(pattern, escape="\\"),
                ),
            )
            .order_by(MediaItem.sort_title)
            .limit(CANDIDATES)
        )
    ).all()
    want = music.norm(text)
    hits: list[tuple[int, str, uuid.UUID]] = []
    for item, tags in rows:
        track = music.track_of(item, tags, None)
        title, artist = music.norm(track.title or ""), music.norm(track.artist or "")
        if want in title:
            score = _rank(track.title, text)
        elif want in artist:
            score = 3 + _rank(track.artist or "", text)
        else:
            continue  # alleen in een andere tag (album, songtekst): dat is een albumhit
        hits.append((score, title, item.node_id))
    hits.sort(key=lambda h: (h[0], h[1]))
    out.tracks = await _smart_tracks(reader, [(node_id, 0, None) for _, _, node_id in hits], limit)

    live = music._live(library_ids)
    albums = (
        await reader.session.scalars(
            select(MediaAlbum)
            .join(live, live.c.album_id == MediaAlbum.id)
            .where(
                MediaAlbum.library_id.in_(library_ids),
                or_(
                    MediaAlbum.title.ilike(pattern, escape="\\"),
                    MediaAlbum.album_artist.ilike(pattern, escape="\\"),
                ),
            )
            .order_by(MediaAlbum.sort_title)
            .limit(CANDIDATES)
        )
    ).all()
    shown = await music._shown(reader, albums)
    visible = [a for a in albums if a.id in shown]
    visible.sort(
        key=lambda a: (
            min(_rank(a.title, text), 3 + _rank(a.album_artist or "", text)),
            a.sort_title,
        )
    )
    picked = visible[:limit]
    out.albums = await music.cards(reader, [(a, *shown[a.id]) for a in picked])

    counts: dict[str, int] = {}
    names: dict[str, str] = {}
    for album in visible:
        name = album.album_artist or ""
        if not name or music.norm(text) not in music.norm(name):
            continue
        key = music.artist_key(name)
        counts[key] = counts.get(key, 0) + 1
        names.setdefault(key, name)
    artists = [Artist(key=k, name=names[k], album_count=n) for k, n in counts.items()]
    artists.sort(key=lambda a: (_rank(a.name, text), music.music_sort(a.name)))
    out.artists = artists[:limit]
    return out
