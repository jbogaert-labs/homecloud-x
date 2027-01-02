"""Disk usage (plugin `schijfgebruik`, app/schijfgebruik.py, docs/schijfgebruik.md): your own
files. Not for guests. The disk of the server is in routers/schijfscan.py.

    GET  /api/v1/schijfgebruik?folder=            → one folder: {path, folder, items, rest}
    GET  /api/v1/schijfgebruik/overzicht?folder=  → {types, kinds, ages, months, sizes, junk, …}
    GET  /api/v1/schijfgebruik/bestanden?folder=&type=&mime=&age=&year=&month=&klasse=&junk=&q=
                                         &sort=&offset=                 → {items, more}
    GET  /api/v1/schijfgebruik/mappen?folder=&leeg= → the largest (or the empty) folders: {items}
    POST /api/v1/schijfgebruik/versies            {folder?, keep, older_days} → {removed, bytes}

Without `folder`: everything of the user. Files go to the trash through the normal files API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import schijfgebruik as S
from app import usage
from app.db import Session
from app.errors import fail
from app.models import Node, User, Version, now
from app.routers.files import Store, collect_garbage, drop_ref
from app.schijfscan import MAP_BLOCKS, MAP_DEPTH, MAP_SHARE, SIZES
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/schijfgebruik", tags=["schijfgebruik"])
PAGE = 100
Age = Literal["", "month", "year", "two_years", "five_years", "older"]


async def _user(user: CurrentUser) -> User:
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[User, Depends(_user)]


def _not_found():
    return fail(404, "not_found", "Niet gevonden")


async def _scope(session: AsyncSession, user: User, folder: uuid.UUID | None) -> list[Any]:
    """The condition for "somewhere in this folder" (nothing: all your files)."""
    if folder is None or folder == user.root_id:
        return []
    path = await session.scalar(
        select(Node.mpath).where(Node.id == folder, *S.mine(user.id, "dir"))
    )
    if path is None:
        raise _not_found()
    return [Node.mpath.like(f"{path}%")]


def _iso(at: datetime) -> str:
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).isoformat()


def _brief(f: S.Folder) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "name": f.name,
        "kind": "dir",
        "type": f.main_type,
        "size": f.size,
        "versions": f.versions,
        "files": f.files,
        "modified_at": _iso(f.changed) if f.changed else None,
    }


@router.get("")
async def folder_usage(
    user: Me, session: Session, folder: uuid.UUID | None = None
) -> dict[str, Any]:
    folders = await S.tree(session, user.id)
    here = folders.get(folder or user.root_id)
    if here is None:
        raise _not_found()
    # The map shows what is in a folder as blocks inside its block, as deep as it stays visible:
    # a folder is opened up when it takes at least four times the smallest block that is drawn
    least = max(1, int(here.total * MAP_SHARE))
    near = [here, *sorted(here.children, key=lambda f: -f.total)[: S.SHOWN]]
    opened = {f.id: 1 for f in near}  # folder → how deep it is on the map
    todo = [f for f in near[1:] if f.total >= 4 * least]
    while todo and len(opened) < MAP_BLOCKS:
        f = todo.pop()
        for c in f.children:
            if c.total >= 4 * least and opened[f.id] < MAP_DEPTH - 1:
                opened[c.id] = opened[f.id] + 1
                todo.append(c)
    files: dict[uuid.UUID, list[dict[str, Any]]] = {}
    ranked = (
        select(
            Node.id,
            Node.parent_id,
            Node.name,
            Node.ftype.label("ftype"),
            Node.size,
            Node.modified_at,
            func.row_number()
            .over(partition_by=Node.parent_id, order_by=(Node.size.desc(), Node.id))
            .label("place"),
        )
        .where(*S.mine(user.id), Node.parent_id.in_(list(opened)))
        .subquery()
    )
    for r in await session.execute(
        select(ranked)
        .where(or_(ranked.c.place <= S.NESTED, ranked.c.parent_id == here.id))
        .where(ranked.c.place <= S.SHOWN)
        .order_by(ranked.c.place)
    ):
        files.setdefault(r.parent_id, []).append(
            {
                "id": str(r.id),
                "name": r.name,
                "kind": "file",
                "type": r.ftype,
                "size": r.size,
                "versions": 0,
                "files": 1,
                "modified_at": _iso(r.modified_at),
            }
        )
    left = [MAP_BLOCKS]

    def inside(f: S.Folder) -> list[dict[str, Any]]:
        nested = [_brief(c) for c in f.children if c.total >= least or f.id in near_ids]
        nested += [x for x in files.get(f.id, []) if x["size"] >= least or f.id in near_ids]
        nested.sort(key=lambda x: -(x["size"] + x["versions"]))
        nested = nested[: S.NESTED]
        left[0] -= len(nested)
        for x in nested:
            if x["kind"] == "dir" and uuid.UUID(x["id"]) in opened and left[0] > 0:
                x["children"] = inside(folders[uuid.UUID(x["id"])])
        return nested

    near_ids = {f.id for f in near[1:]}
    items = [{**_brief(f), "children": inside(f)} for f in near[1:]]
    items += files.get(here.id, [])
    items.sort(key=lambda x: (-(x["size"] + x["versions"]), x["name"].casefold()))
    items = items[: S.SHOWN]
    return {
        "path": [{"id": str(f.id), "name": f.name} for f in S.path_of(folders, here.id)],
        "folder": _brief(here),
        "items": items,
        # What does not fit in the list, or are versions of the files directly in this folder
        "rest": max(0, here.total - sum(x["size"] + x["versions"] for x in items)),
    }


@router.get("/overzicht")
async def overview(user: Me, session: Session, folder: uuid.UUID | None = None) -> dict[str, Any]:
    scope = [*S.mine(user.id), *await _scope(session, user, folder)]
    size, count = func.coalesce(func.sum(Node.size), 0), func.count()

    async def by(column: Any, limit: int = 50) -> list[dict[str, Any]]:
        group = column.label("k")
        rows = await session.execute(
            select(group, size.label("s"), count)
            .where(*scope)
            .group_by(group)
            .order_by(size.desc())
            .limit(limit)
        )
        return [{"key": k or "", "size": int(s), "files": n} for k, s, n in rows]

    per_blob = (
        select(func.max(Node.size).label("size"), func.count().label("n"))
        .where(*scope, Node.blob_id.is_not(None))
        .group_by(Node.blob_id)
        .having(func.count() > 1)
        .subquery()
    )
    versions = (
        await session.execute(
            select(func.coalesce(func.sum(Version.size), 0), func.count())
            .join(Node, Node.id == Version.node_id)
            .where(*scope)
        )
    ).one()
    own = (await usage.user_usage(session, [user.id])).get(user.id)
    year = extract("year", Node.modified_at).label("y")
    month = extract("month", Node.modified_at).label("m")
    months = await session.execute(
        select(year, month, size, count).where(*scope).group_by(year, month)
    )
    klasse = S.size_class().label("k")
    sizes = await session.execute(select(klasse, size, count).where(*scope).group_by(klasse))
    junk = (await session.execute(select(size, count).where(*scope, S.junk()))).one()
    folders = await S.tree(session, user.id)
    top = folders.get(folder or user.root_id)
    return {
        "types": await by(Node.ftype),
        "kinds": await by(Node.mime, 200),
        "ages": await by(S.age(now())),
        # Per month of the last change; the web app adds them up per year
        "months": sorted(
            (
                {"key": f"{int(y):04d}-{int(m):02d}", "size": int(s), "files": n}
                for y, m, s, n in months
                if y is not None
            ),
            key=lambda x: x["key"],
        ),
        "sizes": [
            {"key": str(int(k)), "from": SIZES[int(k)], "size": int(s), "files": n}
            for k, s, n in sorted(sizes, key=lambda x: int(x[0]))
        ],
        "junk": {"size": int(junk[0]), "count": junk[1]},
        "empty_folders": len(_empty(folders, top)) if top is not None else 0,
        "versions": {"size": int(versions[0]), "count": versions[1]},
        "trash": own.trash_bytes if own else 0,
        "duplicates": int(
            await session.scalar(
                select(func.coalesce(func.sum(per_blob.c.size * (per_blob.c.n - 1)), 0))
            )
            or 0
        ),
        "quota": user.quota_bytes,
        "used": own.used_bytes if own else 0,
    }


@router.get("/bestanden")
async def largest_files(
    user: Me,
    session: Session,
    folder: uuid.UUID | None = None,
    type: Annotated[str, Query(max_length=20)] = "",
    mime: Annotated[str, Query(max_length=255)] = "",
    age: Age = "",
    year: Annotated[int | None, Query(ge=1, le=9999)] = None,
    month: Annotated[int | None, Query(ge=1, le=12)] = None,
    klasse: Annotated[int | None, Query(ge=0, lt=len(SIZES))] = None,
    junk: bool = False,
    q: Annotated[str, Query(max_length=200)] = "",
    sort: Literal["size", "small", "old", "new", "name"] = "size",
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, Any]:
    """The files in a folder and below it, the largest first. `year` and `month` are those of the
    last change, `klasse` is a size class of GET overzicht, `junk` gives only what is probably
    left over, and `q` is a part of the name (* and ? work)."""
    where = [*S.mine(user.id), *await _scope(session, user, folder)]
    if type:
        where.append(Node.ftype == type)
    if mime:
        where.append(Node.mime == mime)
    if age:
        where.append(S.age(now()) == age)
    if year is not None:  # a month counts only together with its year
        where.append(Node.modified_at >= datetime(year, month or 1, 1, tzinfo=UTC))
        after = (year + 1, 1) if month in (None, 12) else (year, month + 1)
        if after[0] <= 9999:
            where.append(Node.modified_at < datetime(*after, 1, tzinfo=UTC))
    if klasse is not None:
        where.append(S.size_class() == klasse)
    if junk:
        where.append(S.junk())
    if q.strip():
        where.append(S.named(q))
    order = {
        "size": Node.size.desc(),
        "small": Node.size,
        "old": Node.modified_at,
        "new": Node.modified_at.desc(),
        "name": Node.search_name,
    }[sort]
    rows = (
        await session.execute(
            select(Node.id, Node.parent_id, Node.name, Node.ftype, Node.size, Node.modified_at)
            .where(*where)
            .order_by(order, Node.id)
            .offset(offset)
            .limit(PAGE + 1)
        )
    ).all()
    names = await _names(session, user)
    return {
        "items": [
            {
                "id": str(r.id),
                "parent_id": str(r.parent_id),
                "name": r.name,
                "type": r.ftype,
                "size": r.size,
                "modified_at": _iso(r.modified_at),
                "path": _path(names, r.parent_id),
            }
            for r in rows[:PAGE]
        ],
        "more": len(rows) > PAGE,
    }


async def _names(session: AsyncSession, user: User) -> dict[uuid.UUID, tuple[Any, str]]:
    rows = await session.execute(
        select(Node.id, Node.parent_id, Node.name).where(*S.mine(user.id, "dir"))
    )
    return {i: (parent, name) for i, parent, name in rows}


def _path(names: dict[uuid.UUID, tuple[Any, str]], folder: uuid.UUID | None) -> str:
    """ "Photos/2024" for a folder; the root itself is not in it."""
    parts = []
    while (found := names.get(folder)) is not None and found[0] is not None:
        parts.append(found[1])
        folder = found[0]
    return "/".join(reversed(parts))


def _empty(folders: dict[uuid.UUID, S.Folder], top: S.Folder) -> list[S.Folder]:
    """The folders below `top` without a single file in them, also not below; of a chain of
    empty folders only the highest."""
    found, todo = [], list(top.children)
    while todo:
        f = todo.pop()
        if f.files or f.versions:
            todo.extend(f.children)
        else:
            found.append(f)
    return found


@router.get("/mappen")
async def largest_folders(
    user: Me, session: Session, folder: uuid.UUID | None = None, leeg: bool = False
) -> dict[str, Any]:
    """On what is directly in them: otherwise every folder above a large one is on top. With
    `leeg`: the folders without any file in them."""
    folders = await S.tree(session, user.id)
    top = folder or user.root_id
    if top not in folders:
        raise _not_found()
    names = {i: (f.parent_id, f.name) for i, f in folders.items()}
    if leeg:
        empty = sorted(_empty(folders, folders[top]), key=lambda f: _path(names, f.id).casefold())
        return {"items": [{**_brief(f), "path": _path(names, f.id)} for f in empty[:PAGE]]}
    todo, found = [folders[top]], []
    while todo:
        f = todo.pop()
        found.append(f)
        todo.extend(f.children)
    found.sort(key=lambda f: -f.own_size)
    return {
        "items": [
            {**_brief(f), "size": f.own_size, "files": f.own_files, "path": _path(names, f.id)}
            for f in found[:PAGE]
            if f.own_files
        ]
    }


class VersionsIn(BaseModel):
    folder: uuid.UUID | None = None
    # Of every file the newest `keep` older versions stay, and those of the last `older_days`
    keep: int = Field(0, ge=0, le=100)
    older_days: int = Field(0, ge=0, le=36_500)


@router.post("/versies")
async def clean_versions(
    body: VersionsIn, user: Me, session: Session, blobs: Store
) -> dict[str, int]:
    """Removes older versions for good; the files themselves stay as they are."""
    scope = [*S.mine(user.id), *await _scope(session, user, body.folder)]
    await session.commit()  # do not wait for the lock with a database connection in hand
    place = (
        func.row_number()
        .over(partition_by=Version.node_id, order_by=(Version.replaced_at.desc(), Version.id))
        .label("place")
    )
    removed = size = 0
    async with blobs.lock:
        ranked = (
            select(Version.id, Version.replaced_at, place)
            .join(Node, Node.id == Version.node_id)
            .where(*scope)
            .subquery()
        )
        query = select(Version).join(ranked, ranked.c.id == Version.id)
        query = query.where(ranked.c.place > body.keep)
        if body.older_days:
            query = query.where(Version.replaced_at < now() - timedelta(days=body.older_days))
        for version in (await session.scalars(query)).all():
            await drop_ref(session, version.blob_id)
            await session.delete(version)
            removed += 1
            size += version.size
        await session.commit()
    if removed:
        await collect_garbage(session, blobs)
    return {"removed": removed, "bytes": size}
