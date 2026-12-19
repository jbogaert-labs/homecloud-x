"""Foto's zoals in PhotoPrism: titel, omschrijving, archief en datum bewerken, de kalender, de
mappen en het jaaroverzicht (app/photo_info.py, migratie 0071).

- GET en PATCH /photos/{id}/info: wat je zelf bij een eigen foto of video zette, en of hij een
  favoriet is. Van een ander, in de prullenbak of geen foto: 404.
- POST /photos/edit: veel foto's tegelijk archiveren of terugzetten, en hun opnamedatum
  verschuiven (een camera met de klok verkeerd) of op één moment zetten.
- GET /photos/calendar: per jaar de maanden met hun aantal en een omslag (de nieuwste foto).
- GET /photos/folders: de eigen mappen met foto's erin (direct), met aantal en omslag.
- GET /photos/year/{year}: een jaaroverzicht: aantallen, per maand, de drukste dag, de meeste
  plaatsen en personen, en een selectie (favorieten eerst, dan verspreid over het jaar).

Alleen eigen foto's van de tijdlijn (gearchiveerd telt niet mee, behalve bij info en edit); een
gast heeft geen eigen foto's: 403. Na een wijziging gaat "photos.changed" naar de eigenaar: de
tijdlijn laadt dan opnieuw.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Path
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors, events, photo_color, photo_info, photo_rows, previews
from app.config import Settings, get_settings
from app.db import Session
from app.geo import places as geo_places
from app.models import Blob, BlobMeta, Favorite, Node, Person, PhotoGeo, PhotoInfo, PhotoPerson
from app.photodate import FIRST_YEAR, LAST_YEAR
from app.routers.files import Utc
from app.routers.photos import (
    COLUMNS,
    PhotoItem,
    item_dict,
    on_timeline,
    owner_only,
    photo_items,
)
from app.search import hooks as search_hooks
from app.search.live import own_live
from app.search.types import Groups, PhotoGroupItem, SearchParams
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1", tags=["foto's"])

CHANGED = "photos.changed"
# Het jaaroverzicht: zoveel foto's in de selectie, plaatsen en personen
HIGHLIGHTS = 24
TOP = 6


class InfoOut(BaseModel):
    title: str | None
    caption: str | None
    archived: bool
    favorite: bool
    # De opnamedatum (zwevende lokale tijd) en of die met de hand gezet is
    taken_at: Utc | None
    date_set: bool
    # Een stack: het RAW-bestand met dezelfde naam ernaast
    raw: uuid.UUID | None = None
    raw_name: str | None = None


class InfoIn(BaseModel):
    title: str | None = Field(default=None, max_length=photo_info.TITLE_CHARS * 2)
    caption: str | None = Field(default=None, max_length=photo_info.CAPTION_CHARS * 2)
    archived: bool | None = None
    # Kloktijd van de foto ("2024-06-01T12:30:00"); een tijdzone erbij telt niet
    taken_at: datetime | None = None
    # Weer de datum uit de foto zelf
    reset_date: bool = False


class EditIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=photo_info.MAX_EDIT)
    archive: bool | None = None
    favorite: bool | None = None
    shift_minutes: int | None = Field(
        default=None, ge=-photo_info.MAX_SHIFT, le=photo_info.MAX_SHIFT
    )
    taken_at: datetime | None = None


class EditOut(BaseModel):
    done: int


class CalendarMonth(BaseModel):
    month: str
    count: int
    cover: PhotoItem | None


class CalendarYear(BaseModel):
    year: int
    count: int
    months: list[CalendarMonth]


class Calendar(BaseModel):
    years: list[CalendarYear]


class PhotoFolder(BaseModel):
    id: uuid.UUID
    name: str
    # De naam van de map erboven (null: direct in je hoofdmap)
    parent: str | None
    count: int
    latest: str
    cover: PhotoItem | None


class PhotoFolders(BaseModel):
    folders: list[PhotoFolder]


class Count(BaseModel):
    key: str
    count: int


class Gear(BaseModel):
    # Camera's en objectieven van je foto's op de tijdlijn (zoals blob_meta ze heeft), meeste eerst
    cameras: list[Count]
    lenses: list[Count]


class TopPlace(BaseModel):
    id: int
    name: str
    country: str
    count: int


class TopPerson(BaseModel):
    id: uuid.UUID
    name: str
    count: int


class YearReview(BaseModel):
    year: int
    total: int
    photos: int
    videos: int
    favorites: int
    days: int
    months: list[Count]
    busiest_day: Count | None
    first: Utc | None
    last: Utc | None
    places: list[TopPlace]
    countries: int
    people: list[TopPerson]
    highlights: list[PhotoItem]
    # De jaren met foto's (voor vorige en volgende)
    years: list[int]


async def _info_out(session: AsyncSession, user_id: uuid.UUID, node: Node) -> InfoOut:
    row = await photo_info.get_info(session, node.id)
    fav = await session.scalar(
        select(Favorite.node_id).where(Favorite.node_id == node.id, Favorite.user_id == user_id)
    )
    raws = await photo_info.raw_partners(session, [node])
    raw = raws.get(node.id)
    return InfoOut(
        raw=raw[0] if raw else None,
        raw_name=raw[1] if raw else None,
        title=row.title if row else None,
        caption=row.caption if row else None,
        archived=bool(row and row.archived_at is not None),
        favorite=fav is not None,
        taken_at=node.taken_at,
        date_set=bool(row and row.date_set),
    )


@router.get("/photos/{node_id}/info")
async def get_info(node_id: uuid.UUID, user: CurrentUser, session: Session) -> InfoOut:
    """Titel, omschrijving, archief, favoriet en de opnamedatum van een eigen foto of video."""
    owner_only(user)
    node = await photo_info.own_photo(session, user, node_id)
    return await _info_out(session, user.id, node)


@router.patch("/photos/{node_id}/info")
async def patch_info(
    node_id: uuid.UUID,
    body: InfoIn,
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
) -> InfoOut:
    """Alleen wat in body staat, verandert; een lege titel of omschrijving haalt hem weg."""
    owner_only(user)
    node = await photo_info.own_photo(session, user, node_id)
    sent = body.model_fields_set
    row = await photo_info.info_row(session, node)
    if "title" in sent:
        row.title = photo_info.clean_line(body.title, photo_info.TITLE_CHARS)
    if "caption" in sent:
        row.caption = photo_info.clean_text(body.caption, photo_info.CAPTION_CHARS)
    if body.archived is not None:
        row.archived_at = datetime.now(UTC) if body.archived else None
    if body.reset_date:
        await photo_info.reset_taken(session, node, row, settings.timezone)
    elif body.taken_at is not None:
        photo_info.set_taken(node, row, photo_info.floating(body.taken_at))
    row.updated_at = datetime.now(UTC)
    await session.commit()
    events.publish([user.id], CHANGED, {"ids": [str(node.id)]})
    return await _info_out(session, user.id, node)


@router.post("/photos/edit")
async def edit(body: EditIn, user: CurrentUser, session: Session) -> EditOut:
    """Veel eigen foto's tegelijk: archiveren (archive true) of terugzetten (false), een ster
    (favorite true) of niet meer (false), de
    opnamedatum verschuiven (shift_minutes) of op één moment zetten (taken_at). Wat niet van jou
    is, valt weg; done zegt hoeveel er bewerkt zijn."""
    owner_only(user)
    if (
        body.archive is None
        and body.favorite is None
        and not body.shift_minutes
        and body.taken_at is None
    ):
        raise errors.fail(422, "invalid_input", "Ongeldige invoer", field="body")
    taken = photo_info.floating(body.taken_at) if body.taken_at is not None else None
    done = await photo_info.batch_edit(
        session,
        user,
        body.ids,
        archive=body.archive,
        favorite=body.favorite,
        shift_minutes=body.shift_minutes,
        taken_at=taken,
    )
    await session.commit()
    if done:
        events.publish([user.id], CHANGED, {"count": done})
    return EditOut(done=done)


def _covers(user_id: uuid.UUID, root_id: uuid.UUID | None, group: Any) -> Any:
    """Per groep (een kolom over node) de nieuwste foto van de tijdlijn, met het aantal."""
    rank = (
        func.row_number()
        .over(
            partition_by=group,
            order_by=(Node.taken_day.desc(), Node.taken_at.desc(), Node.id.desc()),
        )
        .label("rank")
    )
    count = func.count().over(partition_by=group).label("n")
    inner = (
        select(*COLUMNS, group.label("grp"), rank, count)
        .outerjoin(Blob, Blob.sha256 == Node.blob_id)
        .where(*on_timeline(user_id, root_id))
        .subquery()
    )
    return select(inner).where(inner.c.rank == 1)


@router.get("/photos/calendar")
async def calendar(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    background: BackgroundTasks,
) -> Calendar:
    """Per jaar (nieuwste eerst) de maanden met foto's, elk met aantal en omslag."""
    owner_only(user)
    rows = (await session.execute(_covers(user.id, user.root_id, Node.taken_day // 100))).all()
    items = await photo_items(session, user, rows, settings, background)
    by_year: dict[int, list[CalendarMonth]] = {}
    for row, item in zip(rows, items, strict=True):
        m = int(row.grp)
        by_year.setdefault(m // 100, []).append(
            CalendarMonth(month=f"{m // 100:04d}-{m % 100:02d}", count=row.n, cover=item)
        )
    years = []
    for year in sorted(by_year, reverse=True):
        months = sorted(by_year[year], key=lambda c: c.month, reverse=True)
        years.append(CalendarYear(year=year, count=sum(c.count for c in months), months=months))
    return Calendar(years=years)


@router.get("/photos/folders")
async def folders(
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    background: BackgroundTasks,
) -> PhotoFolders:
    """De eigen mappen met foto's of video's direct erin, de map met de nieuwste foto eerst."""
    owner_only(user)
    rows = (await session.execute(_covers(user.id, user.root_id, Node.parent_id))).all()
    items = await photo_items(session, user, rows, settings, background)
    ids = [row.grp for row in rows]
    names: dict[uuid.UUID, tuple[str, uuid.UUID | None]] = {}
    for i in range(0, len(ids), 500):
        for nid, name, parent in await session.execute(
            select(Node.id, Node.name, Node.parent_id).where(Node.id.in_(ids[i : i + 500]))
        ):
            names[nid] = (name, parent)
    parents = {p for _n, p in names.values() if p is not None}
    parent_names: dict[uuid.UUID, str] = {}
    plist = list(parents)
    for i in range(0, len(plist), 500):
        for nid, name in await session.execute(
            select(Node.id, Node.name).where(Node.id.in_(plist[i : i + 500]))
        ):
            parent_names[nid] = name
    out = []
    for row, item in zip(rows, items, strict=True):
        name, parent = names.get(row.grp, ("", None))
        is_root = row.grp == user.root_id
        out.append(
            PhotoFolder(
                id=row.grp,
                name="" if is_root else name,
                parent=None if is_root or parent == user.root_id else parent_names.get(parent),
                count=row.n,
                latest=f"{row.taken_day // 10000:04d}-{row.taken_day // 100 % 100:02d}",
                cover=item,
            )
        )
    out.sort(key=lambda f: f.cover.taken_day if f.cover else 0, reverse=True)
    return PhotoFolders(folders=out)


@router.get("/photos/gear")
async def gear(user: CurrentUser, session: Session) -> Gear:
    """De camera's en objectieven van je foto's (voor de keuzelijsten in Filters), hooguit 100
    van elk, de meeste foto's eerst."""
    owner_only(user)
    out: dict[str, list[Count]] = {}
    for name, col in (("cameras", BlobMeta.camera), ("lenses", BlobMeta.lens)):
        n = func.count().label("n")
        rows = await session.execute(
            select(col, n)
            .select_from(Node)
            .join(BlobMeta, BlobMeta.blob_sha == Node.blob_id)
            .where(*on_timeline(user.id, user.root_id), col.is_not(None), col != "")
            .group_by(col)
            .order_by(n.desc(), col)
            .limit(100)
        )
        out[name] = [Count(key=k, count=c) for k, c in rows]
    return Gear(**out)


def _spread(rows: list[Any], want: int) -> list[Any]:
    """want rijen, zo gelijk mogelijk verspreid over rows (op volgorde)."""
    if len(rows) <= want:
        return rows
    step = len(rows) / want
    return [rows[int(i * step)] for i in range(want)]


@router.get("/photos/year/{year}")
async def year_review(
    year: Annotated[int, Path(ge=FIRST_YEAR, le=LAST_YEAR)],
    user: CurrentUser,
    session: Session,
    settings: Annotated[Settings, Depends(get_settings)],
    background: BackgroundTasks,
) -> YearReview:
    """Het jaaroverzicht van je eigen foto's en video's in dit jaar (van de tijdlijn)."""
    owner_only(user)
    where = on_timeline(user.id, user.root_id) + [
        Node.taken_day >= year * 10000,
        Node.taken_day < (year + 1) * 10000,
    ]
    total, videos, days, first, last = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(Node.mime.like("video/%")),
                func.count(func.distinct(Node.taken_day)),
                func.min(Node.taken_at),
                func.max(Node.taken_at),
            ).where(*where)
        )
    ).one()
    month = (Node.taken_day // 100 % 100).label("m")
    months = [
        Count(key=f"{year:04d}-{m:02d}", count=n)
        for m, n in await session.execute(
            select(month, func.count()).where(*where).group_by(month).order_by(month)
        )
    ]
    n = func.count().label("n")
    busy = (
        await session.execute(
            select(Node.taken_day, n)
            .where(*where)
            .group_by(Node.taken_day)
            .order_by(n.desc(), Node.taken_day)
            .limit(1)
        )
    ).first()
    busiest = None
    if busy is not None:
        d = busy[0]
        busiest = Count(key=f"{d // 10000:04d}-{d // 100 % 100:02d}-{d % 100:02d}", count=busy[1])
    favorites = await session.scalar(
        select(func.count()).where(*where, photo_info.favorite(Node, user.id))
    )

    # Plaatsen (alleen als locatie niet "uit" staat en places.sqlite er is)
    top_places: list[TopPlace] = []
    countries = 0
    if total and await photo_rows.location_on(session, user.id):
        ids = select(Node.id).where(*where)
        counted = (
            await session.execute(
                select(PhotoGeo.place_id, n)
                .where(PhotoGeo.node_id.in_(ids), PhotoGeo.place_id.is_not(None))
                .group_by(PhotoGeo.place_id)
                .order_by(n.desc(), PhotoGeo.place_id)
                .limit(TOP)
            )
        ).all()
        countries = (
            await session.scalar(
                select(func.count(func.distinct(PhotoGeo.country))).where(
                    PhotoGeo.node_id.in_(ids), PhotoGeo.country.is_not(None)
                )
            )
            or 0
        )
        db = geo_places.get(settings)
        if db is not None and counted:
            names = db.names(pid for pid, _c in counted)
            top_places = [
                TopPlace(id=pid, name=row.name, country=row.cc, count=c)
                for pid, c in counted
                if (row := names.get(pid)) is not None
            ]

    # Personen (eigen, niet verborgen)
    people = [
        TopPerson(id=pid, name=name, count=c)
        for pid, name, c in await session.execute(
            select(Person.id, Person.name, n)
            .join(PhotoPerson, PhotoPerson.person_id == Person.id)
            .where(
                Person.owner_id == user.id,
                Person.hidden == 0,
                PhotoPerson.node_id.in_(select(Node.id).where(*where)),
            )
            .group_by(Person.id, Person.name)
            .order_by(n.desc(), Person.name)
            .limit(TOP)
        )
    ]

    # De selectie: favorieten eerst (verspreid), dan de rest verspreid over het jaar
    ordered = (Node.taken_day, Node.taken_at, Node.id)
    fav_rows = (
        await session.execute(
            select(*COLUMNS)
            .outerjoin(Blob, Blob.sha256 == Node.blob_id)
            .where(*where, photo_info.favorite(Node, user.id), Node.mime.like("image/%"))
            .order_by(*ordered)
        )
    ).all()
    picked = _spread(list(fav_rows), HIGHLIGHTS)
    if len(picked) < HIGHLIGHTS:
        chosen = {r.id for r in picked}
        rest_ids = (
            await session.execute(
                select(Node.id).where(*where, Node.mime.like("image/%")).order_by(*ordered)
            )
        ).scalars()
        need = _spread([i for i in rest_ids if i not in chosen], HIGHLIGHTS - len(picked))
        if need:
            more = (
                await session.execute(
                    select(*COLUMNS)
                    .outerjoin(Blob, Blob.sha256 == Node.blob_id)
                    .where(Node.id.in_(need))
                )
            ).all()
            picked += list(more)
    picked.sort(key=lambda r: (r.taken_day, r.taken_at, r.id))
    highlights = await photo_items(session, user, picked, settings, background)

    year_col = (Node.taken_day // 10000).label("y")
    years = [
        y
        for (y,) in await session.execute(
            select(year_col)
            .where(*on_timeline(user.id, user.root_id))
            .group_by(year_col)
            .order_by(year_col.desc())
        )
    ]
    return YearReview(
        year=year,
        total=total,
        photos=total - videos,
        videos=videos,
        favorites=favorites or 0,
        days=days,
        months=months,
        busiest_day=busiest,
        first=first,
        last=last,
        places=top_places,
        countries=countries,
        people=people,
        highlights=highlights,
        years=years,
    )


# --- Zoeken: eigen foto's met deze woorden in titel of omschrijving ---------------------------

SEARCH_GROUP = 12


async def search_group(session: AsyncSession, user: Any, p: SearchParams) -> Groups | None:
    """De groep "Foto's" bovenaan de resultaten van /zoeken: eigen foto's waarvan de titel of
    omschrijving bij de vraag past (alleen bij q en op de eerste pagina; hooguit SEARCH_GROUP).
    Titel en omschrijving zijn alleen van de eigenaar, net als de OCR van een foto."""
    q = (p.q or "").strip()
    if not q or p.offset or p.after is not None or user.role == "guest":
        return None
    words = [w for w in q.split() if w][:10]
    conds = []
    for word in words:
        like = f"%{word.lower().replace('%', '').replace('_', '')}%"
        conds.append(
            func.lower(
                func.coalesce(PhotoInfo.title, "") + " " + func.coalesce(PhotoInfo.caption, "")
            ).like(like)
        )
    rows = (
        await session.execute(
            select(*COLUMNS, Node.parent_id, PhotoInfo.title)
            .join(PhotoInfo, PhotoInfo.node_id == Node.id)
            .outerjoin(Blob, Blob.sha256 == Node.blob_id)
            .where(own_live(Node, user.id), Node.taken_day.is_not(None), *conds)
            .order_by(Node.taken_day.desc(), Node.id.desc())
            .limit(SEARCH_GROUP)
        )
    ).all()
    if not rows:
        return None
    settings = get_settings()
    secret = previews.url_key(settings)
    exp = previews.expiry(period=previews.url_period(settings))
    return Groups(
        photos=[
            PhotoGroupItem(
                id=r.id,
                parent_id=r.parent_id,
                name=r.name,
                title=r.title,
                thumb=item_dict(r, secret, exp)["thumb"],
            )
            for r in rows
        ]
    )


search_hooks.register_groups(search_group)
_ = photo_color.NAME  # het opruimwerk van de kleuren meldt zich aan bij de import
