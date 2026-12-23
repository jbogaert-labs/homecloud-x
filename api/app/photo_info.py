"""Wat je zelf bij je foto's zet, zoals in PhotoPrism (tabel photo_info, migratie 0071).

- Titel en omschrijving per foto of video (hooguit TITLE_CHARS en CAPTION_CHARS tekens, zonder
  stuurtekens; leeg is weg).
- Archief: een gearchiveerde foto staat niet meer op de tijdlijn en niet in de herinneringen,
  maar blijft gewoon in Bestanden, in albums en bij zoeken. GET /photos?archived=true toont
  alleen het archief.
- Opnamedatum met de hand: zet taken_at en taken_day van de node en date_set = 1; dan laat
  photodate.retime_nodes hem staan als de EXIF later (opnieuw) gelezen wordt. Terugzetten geeft
  weer de datum uit de inhoud (of de datum van uploaden als die er niet is).
- De filters die alleen voor de tijdlijn gelden (Extra): favorite, lens, folder en archived.

Alles alleen voor eigen, levende foto's en video's (own_live met een opnamedag); van een ander:
404, zoals overal bij foto's.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import Query
from sqlalchemy import ColumnElement, and_, delete, exists, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app import errors, photodate
from app.db import lock_tree
from app.models import Blob, BlobColor, BlobMeta, Favorite, Node, PhotoInfo, User
from app.search.live import own_live
from app.text import CONTROL, fold

TITLE_CHARS = 200
CAPTION_CHARS = 4000
LENS_CHARS = 200
# Hooguit zoveel foto's in één keer bewerken (zoals /photos/ids)
MAX_EDIT = 10_000
# Een datum verschuiven: hooguit zo ver (in minuten), 100 jaar
MAX_SHIFT = 100 * 366 * 24 * 60
COLOR_PATTERN = r"^(red|orange|yellow|green|teal|blue|purple|pink|brown|black|white|grey|mono)$"
_LINES = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


# --- Filters ----------------------------------------------------------------------------------


def _cols(n: Any) -> Any:
    return getattr(n, "c", n)


def archived(n: Any) -> ColumnElement[bool]:
    """n is gearchiveerd."""
    return exists().where(PhotoInfo.node_id == _cols(n).id, PhotoInfo.archived_at.is_not(None))


def not_archived(n: Any) -> ColumnElement[bool]:
    """n is niet gearchiveerd. Als NOT IN en niet als NOT EXISTS: PostgreSQL leest de (weinige)
    gearchiveerde foto's dan één keer in een hashtabel, in plaats van photo_info per foto op te
    zoeken (GET /photos/months over 50.000 foto's: ongeveer een derde sneller). n.id is nooit
    NULL en photo_info.node_id is de primaire sleutel (nooit NULL), dus NOT IN en NOT EXISTS
    geven hetzelfde: een NULL in de subquery zou anders elke foto wegfilteren."""
    archived_ids = select(PhotoInfo.node_id).where(PhotoInfo.archived_at.is_not(None))
    return _cols(n).id.not_in(archived_ids)


def favorite(n: Any, user_id: uuid.UUID) -> ColumnElement[bool]:
    return exists().where(Favorite.node_id == _cols(n).id, Favorite.user_id == user_id)


def lens_key(text: str) -> str:
    """Het objectief zoals blob_meta het heeft: gevouwen, zonder stuurtekens, witruimte samen
    (zoals filters_photo.camera_key)."""
    return fold(" ".join(CONTROL.sub(" ", text).split()))[:LENS_CHARS].strip()


def lens(n: Any, value: str) -> ColumnElement[bool]:
    """Precies dit objectief, of een dat met deze woorden begint ("ef 24" vindt "ef 24-70mm")."""
    key = lens_key(value)
    if not key:
        return false()
    same = or_(BlobMeta.lens == key, and_(BlobMeta.lens > key, BlobMeta.lens < key + "\uffff"))
    return exists().where(BlobMeta.blob_sha == _cols(n).blob_id, same)


# --- Stacks: RAW naast een JPEG of HEIC met dezelfde naam in dezelfde map -------------------

# Ruwe bestanden; allemaal met een extensie van drie tekens (de stam is de naam min 4 tekens)
RAW_EXT = ("cr2", "cr3", "nef", "arw", "dng", "raf", "orf", "rw2", "pef", "srw", "x3f", "nrw")
# Wat de stack voor zich heeft (de foto die je ziet)
SHOWN_EXT = ("jpg", "jpeg", "heic", "heif")


def is_raw_name(name: str) -> bool:
    return name.lower().rsplit(".", 1)[-1] in RAW_EXT and "." in name


def stem(name: str) -> str:
    return name.rsplit(".", 1)[0].lower()


def raw_hidden(n: Any) -> ColumnElement[bool]:
    """n is een RAW-bestand met een JPEG of HEIC met dezelfde naam ernaast (levend, van dezelfde
    eigenaar): dan staat alleen die op de tijdlijn (een stack, zoals PhotoPrism)."""
    cols = _cols(n)
    m = Node.__table__.alias("stack_m")
    # Every RAW extension has three letters: one comparison of the last four characters instead
    # of a LIKE per extension, on every photo of the timeline (GET /photos/months, 50k photos)
    raw = func.lower(func.substr(cols.name, func.length(cols.name) - 3)).in_(
        [f".{ext}" for ext in RAW_EXT]
    )
    base = func.lower(func.substr(cols.name, 1, func.length(cols.name) - 4))
    # search_name (fold of the name) finds the sibling through ix_node_parent_order; the
    # comparison on lower(name) keeps the exact rule (capitals do not count, accents do)
    folded = func.substr(cols.search_name, 1, func.length(cols.search_name) - 4)
    sibling = exists().where(
        m.c.parent_id == cols.parent_id,
        m.c.kind == "file",
        m.c.search_name.in_([folded + "." + ext for ext in SHOWN_EXT]),
        m.c.owner_id == cols.owner_id,
        m.c.dead == 0,
        m.c.id != cols.id,
        func.lower(m.c.name).in_([base + "." + ext for ext in SHOWN_EXT]),
    )
    return and_(raw, sibling)


async def raw_partners(
    session: AsyncSession, rows: list[Any]
) -> dict[uuid.UUID, tuple[uuid.UUID, str]]:
    """Per getoonde JPEG of HEIC (id) het RAW-bestand ernaast (id, naam), als dat er is."""
    shown = [r for r in rows if r.name.lower().rsplit(".", 1)[-1] in SHOWN_EXT]
    if not shown:
        return {}
    ids = [r.id for r in shown]
    parents: dict[uuid.UUID, tuple[uuid.UUID | None, uuid.UUID, str]] = {}
    for i in range(0, len(ids), 500):
        for nid, parent, owner, name in await session.execute(
            select(Node.id, Node.parent_id, Node.owner_id, Node.name).where(
                Node.id.in_(ids[i : i + 500])
            )
        ):
            parents[nid] = (parent, owner, stem(name))
    wanted = sorted({p for p, _o, _s in parents.values() if p is not None})
    if not wanted:
        return {}
    # Only the names a RAW partner can have (stem + RAW extension), through the index
    # (parent_id, kind, search_name): a folder with thousands of photos is not scanned for
    # every page (GET /photos/memories, §4.4). search_name is fold(name); the exact match on
    # stem() below keeps the result the same as a comparison without capitals.
    names = sorted({fold(f"{s}.{ext}") for _p, _o, s in parents.values() for ext in RAW_EXT})
    raws: dict[tuple[uuid.UUID, uuid.UUID, str], tuple[uuid.UUID, str]] = {}
    for i in range(0, len(wanted), 100):
        for j in range(0, len(names), 400):
            for nid, parent, owner, name in await session.execute(
                select(Node.id, Node.parent_id, Node.owner_id, Node.name).where(
                    Node.parent_id.in_(wanted[i : i + 100]),
                    Node.kind == "file",
                    Node.search_name.in_(names[j : j + 400]),
                    Node.dead == 0,
                )
            ):
                if is_raw_name(name):
                    raws.setdefault((parent, owner, stem(name)), (nid, name))
    out = {}
    for nid, (parent, owner, base) in parents.items():
        found = raws.get((parent, owner, base)) if parent is not None else None
        if found:
            out[nid] = found
    return out


# --- Oriëntatie en kleur ----------------------------------------------------------------------

ORIENTATIONS = ("portrait", "landscape", "square", "panorama")


def orientation(n: Any, value: str) -> ColumnElement[bool]:
    """Staand, liggend (tot 2:1), vierkant (binnen 5 %) of panorama (2:1 of breder), op de
    afmetingen van de preview (al rechtop gezet)."""
    # Een eigen alias: de vraag van de tijdlijn heeft blob zelf al in zijn FROM
    b = aliased(Blob, name="orient_b")
    w = b.preview_meta["width"].as_float()
    h = b.preview_meta["height"].as_float()
    cond = {
        "portrait": h > w * 1.05,
        "landscape": and_(w > h * 1.05, w < h * 2),
        "square": and_(w <= h * 1.05, h <= w * 1.05),
        "panorama": w >= h * 2,
    }.get(value)
    if cond is None:
        return false()
    return exists().where(b.sha256 == _cols(n).blob_id, w > 0, h > 0, cond)


def color(n: Any, value: str) -> ColumnElement[bool]:
    """Een kleur uit photo_color.COLORS, of "mono" (zwart-wit)."""
    if value == "mono":
        return exists().where(BlobColor.blob_sha == _cols(n).blob_id, BlobColor.mono == 1)
    return exists().where(BlobColor.blob_sha == _cols(n).blob_id, BlobColor.color == value)


def text(n: Any, value: str) -> ColumnElement[bool]:
    """Titel, omschrijving of naam bevat de woorden (elk woord, hoofdletters en accenten maken
    niet uit voor de naam; titel en omschrijving zonder hoofdletters)."""
    words = [w for w in value.split() if w][:10]
    if not words:
        return false()
    cols = _cols(n)
    out = []
    for word in words:
        like = f"%{word.lower().replace('%', '').replace('_', '')}%"
        folded = f"%{fold(word).replace('%', '').replace('_', '')}%"
        out.append(
            or_(
                cols.search_name.like(folded),
                exists().where(
                    PhotoInfo.node_id == cols.id,
                    or_(
                        func.lower(PhotoInfo.title).like(like),
                        func.lower(PhotoInfo.caption).like(like),
                    ),
                ),
            )
        )
    return and_(*out)


@dataclass(frozen=True)
class Extra:
    """De filters van de tijdlijn die niet in het register van zoeken staan."""

    favorite: bool = False
    lens: str | None = None
    folder: uuid.UUID | None = None
    archived: bool = False
    orientation: str | None = None
    color: str | None = None
    q: str | None = None

    def any(self) -> bool:
        return (
            self.favorite
            or bool(self.lens)
            or self.folder is not None
            or self.archived
            or bool(self.orientation or self.color or self.q)
        )

    def where(self, n: Any, user: User) -> list[ColumnElement[bool]]:
        out: list[ColumnElement[bool]] = []
        if self.favorite:
            out.append(favorite(n, user.id))
        if self.lens:
            out.append(lens(n, self.lens))
        if self.folder is not None:
            out.append(_cols(n).parent_id == self.folder)
        if self.orientation:
            out.append(orientation(n, self.orientation))
        if self.color:
            out.append(color(n, self.color))
        if self.q:
            out.append(text(n, self.q))
        return out


def extra_filters(
    favorite: bool = False,
    lens: Annotated[str | None, Query(max_length=LENS_CHARS)] = None,
    folder: uuid.UUID | None = None,
    archived: bool = False,
    orientation: Annotated[
        Literal["portrait", "landscape", "square", "panorama"] | None, Query()
    ] = None,
    color: Annotated[str | None, Query(max_length=16, pattern=COLOR_PATTERN)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> Extra:
    return Extra(
        favorite=favorite,
        lens=lens or None,
        folder=folder,
        archived=archived,
        orientation=orientation,
        color=color,
        q=(q or "").strip() or None,
    )


async def check_extra(session: AsyncSession, user: User, extra: Extra) -> None:
    """Een map die niet van jou is (of in de prullenbak ligt): 404."""
    if extra.folder is None:
        return
    found = await session.scalar(
        select(Node.id).where(
            Node.id == extra.folder, Node.kind == "dir", own_live_dir(Node, user.id)
        )
    )
    if found is None:
        raise errors.fail(404, "not_found", "Niet gevonden")


def own_live_dir(n: Any, me: uuid.UUID) -> ColumnElement[bool]:
    cols = _cols(n)
    return and_(cols.owner_id == me, cols.dead == 0)


# --- Lezen en schrijven -----------------------------------------------------------------------


def clean_line(value: str | None, limit: int) -> str | None:
    """Eén regel: stuurtekens weg, witruimte samen, hooguit limit tekens; leeg is None."""
    if value is None:
        return None
    text = " ".join(CONTROL.sub(" ", value).split())[:limit].strip()
    return text or None


def clean_text(value: str | None, limit: int) -> str | None:
    """Tekst met regels: stuurtekens (behalve een nieuwe regel) weg, hooguit limit tekens."""
    if value is None:
        return None
    text = _LINES.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))[:limit].strip()
    return text or None


async def own_photo(session: AsyncSession, user: User, node_id: uuid.UUID) -> Node:
    """Een eigen, levende foto of video (met opnamedag); anders 404."""
    node = await session.scalar(
        select(Node).where(Node.id == node_id, own_live(Node, user.id), Node.taken_day.is_not(None))
    )
    if node is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    return node


async def own_photo_ids(session: AsyncSession, user: User, ids: list[uuid.UUID]) -> list[uuid.UUID]:
    """Welke van deze ids eigen, levende foto's of video's zijn (de rest valt weg)."""
    found: list[uuid.UUID] = []
    unique = list(dict.fromkeys(ids))
    for i in range(0, len(unique), 500):
        part = unique[i : i + 500]
        found += (
            await session.scalars(
                select(Node.id).where(
                    Node.id.in_(part), own_live(Node, user.id), Node.taken_day.is_not(None)
                )
            )
        ).all()
    return found


async def set_favorites(session: AsyncSession, user: User, ids: list[uuid.UUID], on: bool) -> None:
    """Een ster op (of af) deze eigen bestanden, zoals PUT en DELETE /favorites/{id}."""
    for i in range(0, len(ids), 500):
        part = ids[i : i + 500]
        if not on:
            await session.execute(
                delete(Favorite).where(Favorite.user_id == user.id, Favorite.node_id.in_(part))
            )
            continue
        have = set(
            (
                await session.scalars(
                    select(Favorite.node_id).where(
                        Favorite.user_id == user.id, Favorite.node_id.in_(part)
                    )
                )
            ).all()
        )
        session.add_all(Favorite(user_id=user.id, node_id=n) for n in part if n not in have)


async def get_info(session: AsyncSession, node_id: uuid.UUID) -> PhotoInfo | None:
    return await session.get(PhotoInfo, node_id)


async def info_row(session: AsyncSession, node: Node) -> PhotoInfo:
    """De rij van deze node (een nieuwe als er nog geen was; nog niet geschreven)."""
    row = await session.get(PhotoInfo, node.id)
    if row is None:
        row = PhotoInfo(node_id=node.id, owner_id=node.owner_id, date_set=0)
        session.add(row)
    return row


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def floating(value: datetime) -> datetime:
    """Een opnamedatum van de client als zwevende tijd: de cijfers zoals ze er staan, met tzinfo
    UTC (een tijdzone erbij telt niet: het is de kloktijd van de foto). Buiten 1900-2100: 422."""
    moment = value.replace(tzinfo=UTC)
    if not photodate.FIRST_YEAR <= moment.year <= photodate.LAST_YEAR:
        raise errors.fail(422, "invalid_input", "Ongeldige invoer", field="body.taken_at")
    return moment


def set_taken(node: Node, row: PhotoInfo, taken: datetime) -> None:
    node.taken_at = taken
    node.taken_day = photodate.day_of(taken)
    row.date_set = 1


async def reset_taken(session: AsyncSession, node: Node, row: PhotoInfo, tz: str) -> None:
    """Weer de datum uit de inhoud, of (zonder) die van het neerzetten als kloktijd."""
    blob_taken = None
    if node.blob_id:
        blob_taken = await session.scalar(select(Blob.taken_at).where(Blob.sha256 == node.blob_id))
    photodate.stamp(node, blob_taken_at=blob_taken, fallback=node.created_at, tz=tz)
    row.date_set = 0


def shifted(taken: datetime, minutes: int) -> datetime:
    moment = _aware(taken) + timedelta(minutes=minutes)
    if not photodate.FIRST_YEAR <= moment.year <= photodate.LAST_YEAR:
        raise errors.fail(422, "invalid_input", "Ongeldige invoer", field="body.shift_minutes")
    return moment


async def batch_edit(
    session: AsyncSession,
    user: User,
    ids: list[uuid.UUID],
    *,
    archive: bool | None,
    shift_minutes: int | None,
    taken_at: datetime | None,
    favorite: bool | None = None,
) -> int:
    """Archiveren of terugzetten, favoriet maken of niet meer, en/of de opnamedatum verschuiven of
    op één moment zetten, voor al deze eigen foto's. Geeft hoeveel er bewerkt zijn."""
    found = await own_photo_ids(session, user, ids)
    if not found:
        return 0
    if favorite is not None:
        await set_favorites(session, user, found, favorite)
        if archive is None and not shift_minutes and taken_at is None:
            return len(found)
    if shift_minutes or taken_at is not None:
        await lock_tree(session)
    now = datetime.now(UTC)
    for i in range(0, len(found), 500):
        part = found[i : i + 500]
        nodes = (await session.scalars(select(Node).where(Node.id.in_(part)))).all()
        rows = {
            r.node_id: r
            for r in (
                await session.scalars(select(PhotoInfo).where(PhotoInfo.node_id.in_(part)))
            ).all()
        }
        for node in nodes:
            row = rows.get(node.id)
            if row is None:
                row = PhotoInfo(node_id=node.id, owner_id=node.owner_id, date_set=0)
                session.add(row)
            if archive is not None:
                row.archived_at = now if archive else None
            if taken_at is not None:
                set_taken(node, row, taken_at)
            elif shift_minutes and node.taken_at is not None:
                set_taken(node, row, shifted(node.taken_at, shift_minutes))
            row.updated_at = now
    return len(found)
