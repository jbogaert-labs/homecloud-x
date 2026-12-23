"""De boom die een tv ziet, uit de rijen van media (docs bij app/dlna/__init__.py).

Object-ids (kort, alleen tekens die tv's goed doorgeven):

    0                    de bibliotheken van het account
    L.<bib>              een bibliotheek: films / video's, series, of de drie mappen van muziek
    S.<serie>            de seizoenen van een serie
    Z.<serie>.<n|x>      de afleveringen van een seizoen (x: zonder seizoen)
    M.<bib>.a|r|t        muziek: albums, artiesten, alle nummers
    R.<bib>.<artiest>    de albums van een albumartiest (de naam in urlsafe base64)
    A.<album>            de nummers van een album
    I.<node>             een film, aflevering, video of nummer

Wat je ziet is wat het account in Media ziet: library.seen (eigen bibliotheken en gedeelde), en
per bladzijde Reader.visible (niets in de prullenbak, niets wat uit de bibliotheek verhuisde).
"""

from __future__ import annotations

import base64
import binascii
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import mime as mimes
from app.config import Settings
from app.dlna.didl import FEATURES, Obj, Res
from app.media import library as media_library
from app.media import music
from app.media.items import Reader, is_local_art
from app.models import MediaAlbum, MediaItem, MediaLibrary, MediaProbe, MediaShow, Node, User
from app.storage import BlobStore

VIDEO_KINDS = ("movie", "video")
PLAYABLE = ("movie", "video", "episode", "track")
# Wat tv's beter kennen dan de officiële naam (MiniDLNA en Serviio doen hetzelfde)
MIME_FIX = {"audio/flac": "audio/x-flac", "audio/wav": "audio/x-wav"}
LABELS = {
    "nl": {
        "a": "Albums",
        "r": "Artiesten",
        "t": "Alle nummers",
        "x": "Afleveringen",
        "season": "Seizoen {n}",
        "other": "Overige afleveringen",
    },
    "en": {
        "a": "Albums",
        "r": "Artists",
        "t": "All tracks",
        "x": "Episodes",
        "season": "Season {n}",
        "other": "Other episodes",
    },
}


class NotFound(Exception):
    pass


def _uuid(text: str) -> uuid.UUID:
    try:
        return uuid.UUID(hex=text)
    except ValueError as e:
        raise NotFound from e


def artist_key(name: str) -> str:
    return base64.urlsafe_b64encode(name.encode()).decode().rstrip("=")


def artist_name(key: str) -> str:
    try:
        return base64.urlsafe_b64decode(key + "=" * (-len(key) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError, ValueError) as e:
        raise NotFound from e


def media_mime(name: str, stored: str | None) -> str:
    found = mimes.by_name(name, text=False) or stored or "application/octet-stream"
    return MIME_FIX.get(found, found)


def ext_of(name: str) -> str:
    _, dot, ext = name.rpartition(".")
    ext = ext.lower()
    return ext if dot and ext.isalnum() and len(ext) <= 5 else "bin"


@dataclass
class Row:
    item: MediaItem
    name: str
    size: int
    mime: str | None
    probe: MediaProbe | None


@dataclass
class File:
    path: Path
    size: int
    mime: str
    subtitle: Path | None = None
    subtitle_size: int = 0


class Tree:
    """Eén vraag van een tv (een sessie, een account)."""

    def __init__(
        self, session: AsyncSession, settings: Settings, user: User, base: str, lang: str = "nl"
    ) -> None:
        self.session, self.settings, self.user, self.base = session, settings, user, base
        self.words = LABELS.get(lang, LABELS["nl"])
        self.reader = Reader(session, settings, user, profile="", max_age=None)
        self._libs: dict[uuid.UUID, MediaLibrary] | None = None

    async def libraries(self) -> dict[uuid.UUID, MediaLibrary]:
        if self._libs is None:
            seen = await media_library.seen(self.session, self.user)
            self._libs = {s.library.id: s.library for s in seen}
        return self._libs

    async def library(self, text: str) -> MediaLibrary:
        lib = (await self.libraries()).get(_uuid(text))
        if lib is None:
            raise NotFound
        return lib

    async def update_id(self) -> int:
        libs = list((await self.libraries()).values())
        stamp = max((int(lib.scanned_at.timestamp()) for lib in libs if lib.scanned_at), default=0)
        return (stamp + sum(lib.item_count for lib in libs)) % 2**31

    # -- Browse ---------------------------------------------------------------------------

    async def meta(self, oid: str) -> Obj:
        if oid == "0":
            libs = await self.libraries()
            return Obj("0", "-1", "root", "object.container", True, len(libs))
        kind, _, rest = oid.partition(".")
        if kind == "I":
            rows = await self._rows(MediaItem.node_id == _uuid(rest), limit=1)
            if not rows:
                raise NotFound
            return (await self._items(rows))[0]
        if kind == "L":
            lib = await self.library(rest)
            counts = await media_library.counts(self.session, [lib.id])
            return self._lib(lib, counts.get(lib.id))
        if kind == "M":
            lib_id, _, which = rest.partition(".")
            lib = await self.library(lib_id)
            if lib.kind != "music" or which not in ("a", "r", "t"):
                raise NotFound
            return Obj(
                oid, f"L.{lib.id.hex}", self.words[which], "object.container.storageFolder", True
            )
        if kind == "R":
            lib_id, _, key = rest.partition(".")
            lib = await self.library(lib_id)
            return Obj(
                oid,
                f"M.{lib.id.hex}.r",
                artist_name(key),
                "object.container.person.musicArtist",
                True,
            )
        if kind == "A":
            album = await self._album(rest)
            return self._album_obj(album, f"M.{album.library_id.hex}.a")
        if kind == "S":
            show = await self._show(rest)
            return Obj(
                oid,
                f"L.{show.library_id.hex}",
                show.title,
                "object.container.storageFolder",
                True,
                art=self._art("s", show),
            )
        if kind == "Z":
            show_id, _, season = rest.partition(".")
            show = await self._show(show_id)
            return self._season(show, season, None)
        raise NotFound

    async def children(self, oid: str, start: int, count: int) -> tuple[list[Obj], int]:
        """(objecten op deze bladzijde, totaal). count 0 = alles (de tv mag dat vragen)."""
        count = 500 if count <= 0 else min(count, 500)
        start = max(0, start)
        if oid == "0":
            libs = list((await self.libraries()).values())
            counts = await media_library.counts(self.session, [lib.id for lib in libs])
            out = [self._lib(lib, counts.get(lib.id)) for lib in libs]
            return out[start : start + count], len(out)
        kind, _, rest = oid.partition(".")
        if kind == "L":
            lib = await self.library(rest)
            return await self._lib_children(lib, start, count)
        if kind == "M":
            lib_id, _, which = rest.partition(".")
            lib = await self.library(lib_id)
            if lib.kind != "music":
                raise NotFound
            if which == "a":
                return await self._albums(lib, None, start, count)
            if which == "r":
                return await self._artists(lib, start, count)
            if which == "t":
                where = (MediaItem.library_id == lib.id, MediaItem.kind == "track")
                return await self._page(where, start, count, MediaItem.sort_title)
            raise NotFound
        if kind == "R":
            lib_id, _, key = rest.partition(".")
            lib = await self.library(lib_id)
            return await self._albums(lib, artist_name(key), start, count)
        if kind == "A":
            album = await self._album(rest)
            where = (MediaItem.album_id == album.id, MediaItem.kind == "track")
            return await self._page(
                where, start, count, MediaItem.disc, MediaItem.track, MediaItem.sort_title
            )
        if kind == "S":
            show = await self._show(rest)
            seasons = await self._seasons(show)
            return seasons[start : start + count], len(seasons)
        if kind == "Z":
            show_id, _, season = rest.partition(".")
            show = await self._show(show_id)
            if season == "x":
                which = MediaItem.season.is_(None)
            else:
                try:
                    which = MediaItem.season == int(season)
                except ValueError as e:
                    raise NotFound from e
            where = (MediaItem.show_id == show.id, MediaItem.kind == "episode", which)
            return await self._page(
                where, start, count, MediaItem.episode, MediaItem.absolute, MediaItem.sort_title
            )
        if kind == "I":
            return [], 0
        raise NotFound

    # -- containers -----------------------------------------------------------------------

    def _lib(self, lib: MediaLibrary, n: int | None) -> Obj:
        if lib.kind == "music":
            return Obj(f"L.{lib.id.hex}", "0", lib.name, "object.container.storageFolder", True, 3)
        return Obj(f"L.{lib.id.hex}", "0", lib.name, "object.container.storageFolder", True, n)

    async def _lib_children(self, lib: MediaLibrary, start: int, count: int):
        if lib.kind == "music":
            out = [
                Obj(
                    f"M.{lib.id.hex}.{k}",
                    f"L.{lib.id.hex}",
                    self.words[k],
                    "object.container.storageFolder",
                    True,
                )
                for k in ("a", "r", "t")
            ]
            return out[start : start + count], len(out)
        if lib.kind == "shows":
            return await self._shows(lib, start, count)
        where = (MediaItem.library_id == lib.id, MediaItem.kind.in_(VIDEO_KINDS))
        return await self._page(where, start, count, MediaItem.sort_title, MediaItem.year)

    async def _shows(self, lib: MediaLibrary, start: int, count: int):
        """De series, en daarna de afleveringen zonder serie (los in de bibliotheek)."""
        n_eps = (
            select(MediaItem.show_id, func.count())
            .where(
                MediaItem.library_id == lib.id,
                MediaItem.present.is_(True),
                MediaItem.kind == "episode",
                MediaItem.show_id.is_not(None),
            )
            .group_by(MediaItem.show_id)
        )
        counts = dict((await self.session.execute(n_eps)).all())
        rows = await self.session.scalars(
            select(MediaShow)
            .where(MediaShow.library_id == lib.id, MediaShow.id.in_(list(counts)))
            .order_by(MediaShow.sort_title, MediaShow.id)
        )
        shows = await self.reader.visible_shows(list(rows.all()))
        out: list[Obj] = [
            Obj(
                f"S.{s.id.hex}",
                f"L.{lib.id.hex}",
                s.title,
                "object.container.storageFolder",
                True,
                None,
                art=self._art("s", s),
            )
            for s in shows
        ]
        loose = (
            MediaItem.library_id == lib.id,
            MediaItem.kind.in_(("episode", "video", "movie")),
            MediaItem.show_id.is_(None),
        )
        n_loose = await self._count(loose)
        total = len(out) + n_loose
        page = out[start : start + count]
        if len(page) < count and n_loose:
            more, _ = await self._page(
                loose, max(0, start - len(out)), count - len(page), MediaItem.sort_title
            )
            page.extend(more)
        return page, total

    async def _show(self, text: str) -> MediaShow:
        show = await self.session.get(MediaShow, _uuid(text))
        if show is None or show.library_id not in await self.libraries():
            raise NotFound
        if not await self.reader.visible_shows([show]):
            raise NotFound
        return show

    def _season(self, show: MediaShow, season: str, n: int | None) -> Obj:
        if season == "x":
            title = self.words["x"]
        else:
            if not season.isdigit():
                raise NotFound
            title = self.words["season"].format(n=int(season))
        return Obj(
            f"Z.{show.id.hex}.{season}",
            f"S.{show.id.hex}",
            title,
            "object.container.storageFolder",
            True,
            n,
            art=self._art("s", show),
        )

    async def _seasons(self, show: MediaShow) -> list[Obj]:
        rows = await self.session.execute(
            select(MediaItem.season, func.count())
            .where(
                MediaItem.show_id == show.id,
                MediaItem.present.is_(True),
                MediaItem.kind == "episode",
            )
            .group_by(MediaItem.season)
        )
        found = sorted(rows.all(), key=lambda r: (r[0] is None, r[0] or 0))
        return [self._season(show, "x" if s is None else str(s), n) for s, n in found]

    async def _album(self, text: str) -> MediaAlbum:
        album = await self.session.get(MediaAlbum, _uuid(text))
        if album is None or album.library_id not in await self.libraries():
            raise NotFound
        return album

    def _album_obj(self, album: MediaAlbum, parent: str) -> Obj:
        return Obj(
            f"A.{album.id.hex}",
            parent,
            album.title,
            "object.container.album.musicAlbum",
            True,
            album.track_count,
            art=self._art("a", album),
            artist=album.album_artist,
            date=f"{album.year}-01-01" if album.year else None,
        )

    async def _albums(self, lib: MediaLibrary, artist: str | None, start: int, count: int):
        where = [MediaAlbum.library_id == lib.id, MediaAlbum.track_count > 0]
        parent = f"M.{lib.id.hex}.a"
        if artist is not None:
            where.append(MediaAlbum.album_artist == artist)
            parent = f"R.{lib.id.hex}.{artist_key(artist)}"
        total = await self.session.scalar(
            select(func.count()).select_from(MediaAlbum).where(*where)
        )
        rows = await self.session.scalars(
            select(MediaAlbum)
            .where(*where)
            .order_by(MediaAlbum.sort_title, MediaAlbum.id)
            .offset(start)
            .limit(count)
        )
        return [self._album_obj(a, parent) for a in rows], int(total or 0)

    async def _artists(self, lib: MediaLibrary, start: int, count: int):
        base = (
            select(MediaAlbum.album_artist, func.count())
            .where(MediaAlbum.library_id == lib.id, MediaAlbum.track_count > 0)
            .group_by(MediaAlbum.album_artist)
        )
        rows = (await self.session.execute(base)).all()
        rows.sort(key=lambda r: (r[0] or "").casefold())
        out = [
            Obj(
                f"R.{lib.id.hex}.{artist_key(name)}",
                f"M.{lib.id.hex}.r",
                name or "?",
                "object.container.person.musicArtist",
                True,
                n,
            )
            for name, n in rows[start : start + count]
        ]
        return out, len(rows)

    # -- items ----------------------------------------------------------------------------

    async def _count(self, where: tuple) -> int:
        n = await self.session.scalar(
            select(func.count()).select_from(MediaItem).where(MediaItem.present.is_(True), *where)
        )
        return int(n or 0)

    async def _rows(self, *where: Any, order: tuple = (), start: int = 0, limit: int = 500):
        query = (
            select(MediaItem, Node.name, Node.size, Node.mime, MediaProbe)
            .join(Node, Node.id == MediaItem.node_id)
            .outerjoin(MediaProbe, MediaProbe.blob_sha == Node.blob_id)
            .where(
                MediaItem.present.is_(True),
                MediaItem.kind.in_(PLAYABLE),
                MediaItem.library_id.in_(list(await self.libraries())),
                Node.deleted_at.is_(None),
                *where,
            )
            .order_by(*order, MediaItem.node_id)
            .offset(start)
            .limit(limit)
        )
        rows = [
            Row(i, name, int(size or 0), m, p)
            for i, name, size, m, p in await self.session.execute(query)
        ]
        ok = {i.node_id for i in await self.reader.visible([r.item for r in rows])}
        return [r for r in rows if r.item.node_id in ok]

    async def _page(self, where: tuple, start: int, count: int, *order: Any):
        total = await self._count(where)
        rows = await self._rows(*where, order=order, start=start, limit=count)
        return await self._items(rows), total

    def _art(self, kind: str, obj: Any) -> str | None:
        art = getattr(obj, "art", None) or {}
        for role in ("poster", "cover"):
            if is_local_art(art.get(role)):
                return f"{self.base}/art/{kind}/{obj.id.hex if kind != 'i' else obj.node_id.hex}"
        return None

    async def _subtitles(self, rows: list[Row]) -> dict[uuid.UUID, uuid.UUID]:
        """Per video de eerste externe .srt die nog in de bibliotheek ligt."""
        wanted: dict[uuid.UUID, uuid.UUID] = {}
        for r in rows:
            for sub in r.item.subs or []:
                if isinstance(sub, dict) and sub.get("node"):
                    try:
                        wanted[r.item.node_id] = uuid.UUID(str(sub["node"]))
                    except ValueError:
                        continue
                    break
        if not wanted:
            return {}
        names = dict(
            (
                await self.session.execute(
                    select(Node.id, Node.name).where(Node.id.in_(list(wanted.values())))
                )
            ).all()
        )
        lib_of = {r.item.node_id: r.item.library_id for r in rows}
        roots = await self.reader.roots_of(lib_of.values())
        srt = {k: v for k, v in wanted.items() if str(names.get(v, "")).lower().endswith(".srt")}
        ok = await self.reader.inside({v: roots.get(lib_of[k]) for k, v in srt.items()})
        return {k: v for k, v in srt.items() if v in ok}

    async def _items(self, rows: list[Row]) -> list[Obj]:
        if not rows:
            return []
        subs = await self._subtitles(rows)
        album_ids = {r.item.album_id for r in rows if r.item.album_id}
        albums: dict[uuid.UUID, MediaAlbum] = {}
        if album_ids:
            found = await self.session.scalars(
                select(MediaAlbum).where(MediaAlbum.id.in_(list(album_ids)))
            )
            albums = {a.id: a for a in found}
        show_ids = {r.item.show_id for r in rows if r.item.show_id}
        shows: dict[uuid.UUID, MediaShow] = {}
        if show_ids:
            found = await self.session.scalars(
                select(MediaShow).where(MediaShow.id.in_(list(show_ids)))
            )
            shows = {s.id: s for s in found}
        return [self._item(r, albums, shows, subs.get(r.item.node_id)) for r in rows]

    def _parent(self, i: MediaItem) -> str:
        if i.kind == "episode" and i.show_id:
            return f"Z.{i.show_id.hex}.{'x' if i.season is None else i.season}"
        if i.kind == "track":
            return f"A.{i.album_id.hex}" if i.album_id else f"M.{i.library_id.hex}.t"
        return f"L.{i.library_id.hex}"

    def _item(
        self,
        r: Row,
        albums: dict[uuid.UUID, MediaAlbum],
        shows: dict[uuid.UUID, MediaShow],
        sub: uuid.UUID | None,
    ) -> Obj:
        i, probe = r.item, r.probe
        streams = (probe.streams if probe is not None else None) or []
        video = next(
            (
                s
                for s in streams
                if isinstance(s, dict) and s.get("type") == "video" and not s.get("attached_pic")
            ),
            None,
        )
        audio = next((s for s in streams if isinstance(s, dict) and s.get("type") == "audio"), None)
        dur = probe.duration_ms if probe is not None else None
        url = f"{self.base}/m/{i.node_id.hex}.{ext_of(r.name)}"
        res = Res(
            url,
            media_mime(r.name, r.mime),
            size=r.size,
            duration_ms=dur,
            bitrate=(probe.bit_rate // 8) if probe is not None and probe.bit_rate else None,
            resolution=(
                f"{video['width']}x{video['height']}"
                if video and video.get("width") and video.get("height")
                else None
            ),
            channels=audio.get("channels") if audio else None,
            sample_rate=(probe.audio or {}).get("rate")
            if probe is not None and probe.audio
            else None,
            features=FEATURES,
        )
        obj = Obj(
            f"I.{i.node_id.hex}",
            self._parent(i),
            i.title,
            "object.item.videoItem",
            res=[res],
            description=i.overview,
        )
        if i.year:
            obj.date = f"{i.year}-01-01"
        if i.kind == "movie":
            obj.upnp_class = "object.item.videoItem.movie"
            obj.art = self._art("i", i)
        elif i.kind == "episode":
            show = shows.get(i.show_id) if i.show_id else None
            if i.episode is not None:
                obj.title = f"{i.episode:02d}. {i.title}"
            if show is not None:
                obj.album = show.title
                obj.art = self._art("s", show)
            obj.art = self._art("i", i) or obj.art
            if i.aired:
                obj.date = i.aired.isoformat()
        elif i.kind == "track":
            track = music.track_of(i, probe.tags if probe is not None else None, dur)
            album = albums.get(i.album_id) if i.album_id else None
            obj.upnp_class = "object.item.audioItem.musicTrack"
            obj.title, obj.artist, obj.track = track.title, track.artist, track.track
            if album is not None:
                obj.album = album.title
                obj.art = self._art("a", album)
            obj.description = None
        else:
            obj.art = self._art("i", i)
        if sub is not None:
            obj.subtitle = f"{self.base}/sub/{i.node_id.hex}.srt"
        return obj

    # -- bestanden ------------------------------------------------------------------------

    async def file(self, node_hex: str) -> File:
        rows = await self._rows(MediaItem.node_id == _uuid(node_hex), limit=1)
        if not rows:
            raise NotFound
        node = await self.session.get(Node, rows[0].item.node_id)
        if node is None or not node.blob_id:
            raise NotFound
        blobs = BlobStore(self.settings.blob_dir)
        subs = await self._subtitles(rows)
        out = File(blobs.path(node.blob_id), int(node.size or 0), media_mime(node.name, node.mime))
        if rows[0].item.node_id in subs:
            sub_node = await self.session.get(Node, subs[rows[0].item.node_id])
            if sub_node is not None and sub_node.blob_id:
                out.subtitle = blobs.path(sub_node.blob_id)
                out.subtitle_size = int(sub_node.size or 0)
        return out

    async def subtitle(self, node_hex: str) -> File:
        """De .srt van een video (op het id van de video, niet van de ondertitel)."""
        found = await self.file(node_hex)
        if found.subtitle is None:
            raise NotFound
        return File(found.subtitle, found.subtitle_size, "text/srt")

    async def art(self, kind: str, obj_hex: str) -> File:
        """De poster of hoes van een item (i), serie (s) of album (a), alleen een afbeelding die
        nog onder de map van de bibliotheek ligt."""
        oid = _uuid(obj_hex)
        found: Any
        if kind == "i":
            rows = await self._rows(MediaItem.node_id == oid, limit=1)
            found = rows[0].item if rows else None
        elif kind == "s":
            found = await self._show(obj_hex)
        elif kind == "a":
            found = await self._album(obj_hex)
        else:
            raise NotFound
        if found is None:
            raise NotFound
        art = found.art or {}
        entry = next((art[r] for r in ("poster", "cover") if is_local_art(art.get(r))), None)
        if entry is None:
            raise NotFound
        try:
            node_id = uuid.UUID(str(entry["node"]))
        except ValueError as e:
            raise NotFound from e
        roots = await self.reader.roots_of([found.library_id])
        if node_id not in await self.reader.inside({node_id: roots.get(found.library_id)}):
            raise NotFound
        node = await self.session.get(Node, node_id)
        if node is None or not node.blob_id:
            raise NotFound
        kind_mime = media_mime(node.name, node.mime)
        if not kind_mime.startswith("image/"):
            raise NotFound
        return File(
            BlobStore(self.settings.blob_dir).path(node.blob_id), int(node.size or 0), kind_mime
        )
