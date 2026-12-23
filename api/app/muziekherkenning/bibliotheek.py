"""Wat van een herkend of ontdekt nummer al in je eigen muziekbibliotheek staat, en de radio.

Alleen nummers (media_item kind track) uit muziekbibliotheken die je nu mag lezen: dezelfde
regel als een afspeellijst (media.playlists.readable). Vergelijken gebeurt genormaliseerd
(media.music.norm: zonder hoofdletters, accenten en leestekens); de hoofdartiest zonder gasten
(music.lead_key), zodat "A feat. B" ook bij A hoort.
"""

from __future__ import annotations

import random
import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.media import music, playlists
from app.media.types import Track
from app.models import MediaAlbum, MediaItem, MediaLibrary, Node, User

CANDIDATES = 400  # zoveel rijen hooguit per vraag aan de database
RADIO_MAX = 100
# Wat achter een titel mag staan zonder dat het een ander nummer is: (Remastered 2011), - Live …
_SUFFIX = re.compile(r"\s*[(\[-].*$")


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def title_key(title: str) -> str:
    """De titel zonder toevoeging tussen haakjes of na een streepje, genormaliseerd."""
    return music.norm(_SUFFIX.sub("", title) or title)


@dataclass
class _Row:
    node_id: uuid.UUID
    title: str
    artist: str
    album_artist: str = ""


def _base():
    return (
        select(MediaItem.node_id, MediaItem.title, MediaItem.artist, MediaAlbum.album_artist)
        .join(MediaLibrary, MediaLibrary.id == MediaItem.library_id)
        .join(Node, Node.id == MediaItem.node_id)
        .outerjoin(MediaAlbum, MediaAlbum.id == MediaItem.album_id)
        .where(
            MediaLibrary.kind == "music",
            MediaItem.kind == "track",
            MediaItem.present.is_(True),
            Node.deleted_at.is_(None),
        )
    )


def _rows(found: Iterable) -> list[_Row]:
    return [
        _Row(node_id=n, title=t or "", artist=(a or aa or ""), album_artist=aa or "")
        for n, t, a, aa in found
    ]


async def _readable(session: AsyncSession, user: User, rows: list[_Row]) -> list[_Row]:
    ok = await playlists.readable(session, user, [r.node_id for r in rows])
    return [r for r in rows if r.node_id in ok]


async def find(
    session: AsyncSession, user: User, wanted: Sequence[tuple[str, str]]
) -> list[list[str]]:
    """Per (titel, artiest) de node-id's (als tekst) van dat nummer in je bibliotheek."""
    out: list[list[str]] = []
    for title, artist in wanted:
        key = title_key(title)
        lead = music.lead_key(artist)
        word = _SUFFIX.sub("", title).strip()[:60] or title[:60]
        if not key or not word:
            out.append([])
            continue
        found = _rows(
            await session.execute(
                _base().where(MediaItem.title.ilike(_like(word))).limit(CANDIDATES)
            )
        )
        hits = [
            r
            for r in found
            if title_key(r.title) == key and (not lead or music.lead_key(r.artist) == lead)
        ]
        hits = await _readable(session, user, hits)
        out.append([str(r.node_id) for r in hits[:5]])
    return out


async def _artist_rows(
    session: AsyncSession, user: User, names: Sequence[str], per_artist: int
) -> dict[str, list[_Row]]:
    leads = {music.lead_key(n): n for n in names if music.lead_key(n)}
    out: dict[str, list[_Row]] = {k: [] for k in leads}
    for lead, name in leads.items():
        word = music.without_guests(name).strip()[:60]
        found = _rows(
            await session.execute(
                _base()
                .where(
                    or_(
                        MediaItem.artist.ilike(_like(word)),
                        MediaAlbum.album_artist.ilike(_like(word)),
                    )
                )
                .limit(CANDIDATES)
            )
        )
        hits = [r for r in found if music.lead_key(r.artist) == lead]
        out[lead] = (await _readable(session, user, hits))[:per_artist]
    return out


async def artist_tracks(
    session: AsyncSession, user: User, names: Sequence[str], per_artist: int = 25
) -> dict[str, list[uuid.UUID]]:
    """Per artiest (lead_key) de nummers in je bibliotheek, hooguit per_artist."""
    rows = await _artist_rows(session, user, names, per_artist)
    return {lead: [r.node_id for r in found] for lead, found in rows.items()}


async def radio(
    session: AsyncSession,
    user: User,
    seed: str,
    similar: Sequence[str],
    rng: random.Random | None = None,
) -> list[Track]:
    """Een rij uit je bibliotheek: nummers van de artiest en van gelijkaardige artiesten,
    door elkaar, de artiest zelf ongeveer een derde. Hooguit RADIO_MAX."""
    rng = rng or random.Random()
    by_artist = await artist_tracks(session, user, [seed, *similar], per_artist=40)
    seed_ids = list(by_artist.get(music.lead_key(seed), []))
    other = [n for lead, ids in by_artist.items() if lead != music.lead_key(seed) for n in ids]
    rng.shuffle(seed_ids)
    rng.shuffle(other)
    picked: list[uuid.UUID] = []
    while (seed_ids or other) and len(picked) < RADIO_MAX:
        if seed_ids:
            picked.append(seed_ids.pop())
        for _ in range(2):
            if other and len(picked) < RADIO_MAX:
                picked.append(other.pop())
    found = await playlists.tracks(session, picked)
    return [found[n] for n in picked if n in found]


async def library_artists(
    session: AsyncSession, user: User, names: Sequence[str]
) -> dict[str, str]:
    """Welke van deze artiesten nummers in je bibliotheek hebben: naam → sleutel voor
    /muziek/artiest/{sleutel}."""
    found = await _artist_rows(session, user, names, per_artist=CANDIDATES)
    out: dict[str, str] = {}
    for name in names:
        lead = music.lead_key(name)
        # De pagina van een artiest gaat over albumartiesten (music.artists)
        album = next(
            (r for r in found.get(lead, []) if music.lead_key(r.album_artist) == lead), None
        )
        if album is not None:
            out[name] = music.artist_key(album.album_artist)
    return out
