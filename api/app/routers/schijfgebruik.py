"""Disk usage (plugin `schijfgebruik`, app/schijfgebruik.py, docs/schijfgebruik.md). Not for guests.

    GET  /api/v1/schijfgebruik?folder=            → one folder: {path, folder, items, rest}
    GET  /api/v1/schijfgebruik/overzicht?folder=  → {types, kinds, ages, versions, trash, …}
    GET  /api/v1/schijfgebruik/bestanden?folder=&type=&mime=&age=&sort=&offset= → {items, more}
    GET  /api/v1/schijfgebruik/mappen?folder=     → the largest folders: {items}
    POST /api/v1/schijfgebruik/versies            {folder?, keep, older_days} → {removed, bytes}
    GET  /api/v1/schijfgebruik/server?root=&path= → a folder on the disk of this node (admin)

Without `folder`: everything of the user. Files go to the trash through the normal files API."""

from __future__ import annotations

import asyncio
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from threading import Event
from typing import Annotated, Any, Literal

import anyio.to_thread
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import schijfgebruik as S
from app import usage
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import Node, User, Version, now
from app.routers.files import Store, collect_garbage, drop_ref
from app.security import AdminUser, CurrentUser

router = APIRouter(prefix="/api/v1/schijfgebruik", tags=["schijfgebruik"])
PAGE = 100
Age = Literal["", "month", "year", "two_years", "five_years", "older"]
_scanning = asyncio.Lock()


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
    }


@router.get("")
async def folder_usage(
    user: Me, session: Session, folder: uuid.UUID | None = None
) -> dict[str, Any]:
    folders = await S.tree(session, user.id)
    here = folders.get(folder or user.root_id)
    if here is None:
        raise _not_found()
    # The files of this folder and, for the map, of the folders in it
    near = [here, *sorted(here.children, key=lambda f: -f.total)[: S.SHOWN]]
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
        .where(*S.mine(user.id), Node.parent_id.in_([f.id for f in near]))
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
    items = []
    for f in near[1:]:
        nested = [_brief(c) for c in f.children] + files.get(f.id, [])
        nested.sort(key=lambda x: -(x["size"] + x["versions"]))
        items.append({**_brief(f), "children": nested[: S.NESTED]})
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
    return {
        "types": await by(Node.ftype),
        "kinds": await by(Node.mime, 30),
        "ages": await by(S.age(now())),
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
    sort: Literal["size", "old", "new"] = "size",
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, Any]:
    where = [*S.mine(user.id), *await _scope(session, user, folder)]
    if type:
        where.append(Node.ftype == type)
    if mime:
        where.append(Node.mime == mime)
    if age:
        where.append(S.age(now()) == age)
    order = {
        "size": Node.size.desc(),
        "old": Node.modified_at,
        "new": Node.modified_at.desc(),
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


@router.get("/mappen")
async def largest_folders(
    user: Me, session: Session, folder: uuid.UUID | None = None
) -> dict[str, Any]:
    """On what is directly in them: otherwise every folder above a large one is on top."""
    folders = await S.tree(session, user.id)
    top = folder or user.root_id
    if top not in folders:
        raise _not_found()
    todo, found = [folders[top]], []
    while todo:
        f = todo.pop()
        found.append(f)
        todo.extend(f.children)
    found.sort(key=lambda f: -f.own_size)
    names = {i: (f.parent_id, f.name) for i, f in folders.items()}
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


@router.get("/server")
async def server(
    admin: AdminUser,
    settings: Annotated[Settings, Depends(get_settings)],
    root: Annotated[str, Query(max_length=20)] = "data",
    path: Annotated[str, Query(max_length=4000)] = "",
) -> dict[str, Any]:
    try:
        base, full = await anyio.to_thread.run_sync(S.inside, settings, root, path)
    except S.NotAllowed:
        raise _not_found() from None
    if _scanning.locked():
        raise fail(
            409, "disk_scan_busy", "Er wordt al een schijf gelezen; probeer zo meteen opnieuw"
        )
    stop = Event()
    async with _scanning:
        try:
            entries, complete = await anyio.to_thread.run_sync(
                S.scan, full, stop, abandon_on_cancel=True
            )
        finally:
            stop.set()  # when the user leaves, the thread stops too
    disk = await anyio.to_thread.run_sync(shutil.disk_usage, full)
    rest = entries[S.SHOWN :]
    relative = "" if full == base else full[len(base.rstrip("/")) + 1 :]
    return {
        "roots": [{"id": i, "path": p} for i, p in S.roots(settings).items()],
        "root": root,
        "path": relative,
        "size": sum(e.size for e in entries),
        "files": sum(e.files for e in entries),
        "items": [e.out() for e in entries[: S.SHOWN]],
        "rest": sum(e.size for e in rest),
        "complete": complete,
        "disk": {"total": disk.total, "used": disk.used, "free": disk.free},
    }
