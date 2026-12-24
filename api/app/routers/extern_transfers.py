"""External storage: the transfer queue, comparing folders, permissions and the sites of FileZilla
(plugin `extern`, app/extern/transfers.py, docs/externe-opslag.md). For the signed-in user only.

    GET    /api/v1/extern/queue                      → {items, counts, truncated}
    POST   /api/v1/extern/queue                      → {added} (Files ↔ server)
    POST   /api/v1/extern/queue/action               → 204 (pause, resume, remove, clear)
    POST   /api/v1/extern/queue/upload               → [{id, done}] (files from the browser)
    PUT    /api/v1/extern/queue/{id}/data?offset=    → {done, complete} (the next piece)
    POST   /api/v1/extern/{id}/compare               → {items, same, truncated}
    POST   /api/v1/extern/{id}/chmod                 → {changed}
    POST   /api/v1/extern/import/filezilla           → {added, skipped}
"""

from __future__ import annotations

import posixpath
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

import anyio
import anyio.to_thread
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import case, delete, func, select, update

from app import diskguard, extern
from app.db import Session
from app.errors import fail
from app.extern import ExternError, filezilla
from app.extern import transfers as queue
from app.models import ExternTransfer
from app.nas.vfs import IdVfs, VfsError
from app.routers.extern import Cfg, Me, _fail, _get, _path, _remember, _vfs_fail, _writable

router = APIRouter(prefix="/api/v1/extern", tags=["extern"])
SHOWN = 500
MAX_QUEUED = 50_000
PIECE = 64 * 1024 * 1024
OnExists = Literal["overwrite", "skip", "different", "rename"]


def _public(t: ExternTransfer) -> dict:
    return {
        "id": str(t.id),
        "connection_id": t.connection_id,
        "direction": t.direction,
        "path": t.path,
        "is_dir": t.is_dir,
        "state": t.state,
        "size": t.size,
        "done": t.done,
        "error": t.error,
        "tries": t.tries,
        "next_at": queue.utc(t.next_at).isoformat() if t.next_at else None,
        "finished_at": queue.utc(t.finished_at).isoformat() if t.finished_at else None,
    }


@router.get("/queue")
async def list_queue(user: Me, session: Session) -> dict:
    """What is busy first, then what failed, what waits, and what is done (latest first)."""
    # One question: between two, a transfer could change state and be in neither answer
    state = ExternTransfer.state
    group = case(
        (state.in_(("running", "receiving")), 0),
        (state == "failed", 1),
        (state.in_(("waiting", "paused")), 2),
        else_=3,
    )
    out = list(
        await session.scalars(
            select(ExternTransfer)
            .where(ExternTransfer.user_id == user.id)
            .order_by(
                group,
                ExternTransfer.finished_at.desc(),
                ExternTransfer.created_at,
                ExternTransfer.path,
            )
            .limit(SHOWN)
        )
    )
    counts = await queue.counts(session, user.id)
    return {
        "items": [_public(t) for t in out],
        "counts": counts,
        "truncated": sum(c["count"] for c in counts.values()) > len(out),
    }


class ItemIn(BaseModel):
    # up: the file or folder in Files goes into the folder `path` on the server.
    # down: `path` on the server goes into the folder folder_id in Files.
    path: str = Field(max_length=4000)
    node_id: uuid.UUID | None = None
    folder_id: uuid.UUID | None = None


class QueueIn(BaseModel):
    connection_id: str = Field(max_length=64)
    direction: Literal["up", "down"]
    items: list[ItemIn] = Field(min_length=1, max_length=5000)
    on_exists: OnExists = "overwrite"


async def _room(session, user_id: uuid.UUID, extra: int) -> None:
    have = await session.scalar(
        select(func.count())
        .select_from(ExternTransfer)
        .where(
            ExternTransfer.user_id == user_id,
            ExternTransfer.state.notin_(("done", "skipped")),
        )
    )
    if (have or 0) + extra > MAX_QUEUED:
        raise fail(409, "extern_queue_full", "De wachtrij is vol")


@router.post("/queue", status_code=201)
async def add_to_queue(body: QueueIn, user: Me, session: Session, settings: Cfg) -> dict:
    c = await _get(session, settings, user, body.connection_id)
    if body.direction == "up":
        _writable(c)
    await _room(session, user.id, len(body.items))
    vfs = IdVfs(settings, user.id, writable=False)
    batch, now = uuid.uuid4(), datetime.now(UTC)
    for item in body.items:
        _path(c, item.path)
        path = extern.clean(item.path)
        wanted = item.node_id if body.direction == "up" else item.folder_id
        if wanted is None:
            raise fail(422, "extern_invalid", "Ongeldige naam of instelling")
        try:
            entry = await vfs.entry(wanted)
        except VfsError as e:
            raise _vfs_fail(e) from None
        if body.direction == "up":
            path = posixpath.join(path, entry.name)
        elif not entry.is_dir:
            raise _vfs_fail(VfsError("not_dir"))
        session.add(
            ExternTransfer(
                user_id=user.id,
                connection_id=c.id,
                batch=batch,
                direction=body.direction,
                path=path,
                is_dir=entry.is_dir and body.direction == "up",
                size=entry.size if body.direction == "up" else 0,
                node_id=item.node_id if body.direction == "up" else None,
                folder_id=item.folder_id if body.direction == "down" else None,
                on_exists=body.on_exists,
                created_at=now,
            )
        )
    await session.commit()
    queue.wake.set()
    return {"added": len(body.items)}


class ActionIn(BaseModel):
    action: Literal["pause", "resume", "remove", "clear"]
    # Without ids: everything it can apply to (clear: what is done)
    ids: list[uuid.UUID] | None = Field(None, max_length=1000)


@router.post("/queue/action", status_code=204)
async def queue_action(body: ActionIn, user: Me, session: Session, settings: Cfg) -> Response:
    mine = [ExternTransfer.user_id == user.id]
    if body.ids is not None:
        mine.append(ExternTransfer.id.in_(body.ids))
    state = ExternTransfer.state
    if body.action == "pause":
        await session.execute(
            update(ExternTransfer)
            .where(*mine, state.in_(("waiting", "running")))
            .values(state="paused", next_at=None)
        )
    elif body.action == "resume":
        await session.execute(
            update(ExternTransfer)
            .where(*mine, state.in_(("paused", "failed", "waiting")))
            .values(state="waiting", next_at=None, tries=0, error=None)
        )
    else:
        where = [*mine, state.in_(("done", "skipped"))] if body.action == "clear" else mine
        gone = list(await session.scalars(select(ExternTransfer.id).where(*where)))
        running = set(
            await session.scalars(select(ExternTransfer.id).where(*where, state == "running"))
        )
        await session.execute(delete(ExternTransfer).where(*where))
        await session.commit()
        for transfer_id in gone:
            if transfer_id not in running:  # the runner cleans up what it is still using
                await anyio.Path(queue.staging(settings, transfer_id)).unlink(missing_ok=True)
    await session.commit()
    queue.wake.set()
    return Response(status_code=204)


# -- from the browser ---------------------------------------------------------------------------


class UploadFile(BaseModel):
    name: str = Field(min_length=1, max_length=4000)  # with its folders: "Holiday/2026/a.jpg"
    size: int = Field(0, ge=0)
    is_dir: bool = False


class UploadIn(BaseModel):
    connection_id: str = Field(max_length=64)
    path: str = Field("/", max_length=4000)
    files: list[UploadFile] = Field(min_length=1, max_length=1000)
    on_exists: OnExists = "overwrite"


@router.post("/queue/upload", status_code=201)
async def add_upload(body: UploadIn, user: Me, session: Session, settings: Cfg) -> list[dict]:
    """Announce files; their content follows in pieces (put_data). A file that was already half
    here (same place, name and size) continues where it stopped."""
    c = await _get(session, settings, user, body.connection_id)
    _writable(c)
    _path(c, body.path)
    await _room(session, user.id, len(body.files))
    base = extern.clean(body.path)
    limit = settings.max_upload_bytes
    if limit and any(f.size > limit for f in body.files):
        raise _vfs_fail(VfsError("no_room"))
    half = {
        (t.path, t.size): t
        for t in await session.scalars(
            select(ExternTransfer).where(
                ExternTransfer.user_id == user.id,
                ExternTransfer.connection_id == c.id,
                ExternTransfer.state == "receiving",
            )
        )
    }
    batch, now = uuid.uuid4(), datetime.now(UTC)
    rows = []
    for f in body.files:
        _path(c, f.name)
        rel = extern.clean(f.name)
        if rel == "/":
            raise _fail(ExternError("invalid"))
        path = extern.clean(posixpath.join(base, rel.lstrip("/")))
        old = half.pop((path, f.size), None)
        if old is not None and not f.is_dir:
            rows.append(old)
            continue
        row = ExternTransfer(
            id=uuid.uuid4(),
            user_id=user.id,
            connection_id=c.id,
            batch=batch,
            direction="up",
            path=path,
            is_dir=f.is_dir,
            staged=True,
            depth=rel.count("/") - (0 if f.is_dir else 1),
            size=0 if f.is_dir else f.size,
            on_exists=body.on_exists,
            state="waiting" if f.is_dir else "receiving",
            created_at=now,
        )
        session.add(row)
        rows.append(row)
    await session.flush()
    out = []
    for row in rows:
        done = 0
        if not row.is_dir:
            file = anyio.Path(queue.staging(settings, row.id))
            done = (await file.stat()).st_size if await file.exists() else 0
            if row.size == 0:
                await file.touch()
                row.state = "waiting"
        out.append({"id": str(row.id), "done": done, "complete": row.state == "waiting"})
    await session.commit()
    queue.wake.set()
    return out


@router.put("/queue/{transfer_id}/data")
async def put_data(
    transfer_id: uuid.UUID,
    request: Request,
    user: Me,
    session: Session,
    settings: Cfg,
    offset: Annotated[int, Query(ge=0)],
) -> dict:
    """The next piece of a file from the browser. 409 extern_offset with `done` when the server
    has another number of bytes: continue there."""
    row = await session.get(ExternTransfer, transfer_id)
    if row is None or row.user_id != user.id or not row.staged:
        raise fail(404, "not_found", "Niet gevonden")
    size, state = row.size, row.state
    await session.commit()
    if state != "receiving":
        return {"done": size, "complete": True}
    file = queue.staging(settings, transfer_id)
    have = (await anyio.Path(file).stat()).st_size if await anyio.Path(file).exists() else 0
    if have != offset:
        raise fail(409, "extern_offset", "Ga verder vanaf een ander punt", done=have)
    if size - have > await anyio.to_thread.run_sync(diskguard.room, file.parent):
        raise _vfs_fail(VfsError("no_room"))
    room = min(size - have, PIECE)
    got = 0
    async with await anyio.open_file(file, "ab") as f:
        async for chunk in request.stream():
            got += len(chunk)
            if got > room:
                raise fail(413, "extern_invalid", "Ongeldige naam of instelling")
            await f.write(chunk)
    done = have + got
    complete = done >= size
    await session.execute(
        update(ExternTransfer)
        .where(ExternTransfer.id == transfer_id, ExternTransfer.state == "receiving")
        .values(done=0 if complete else done, state="waiting" if complete else "receiving")
    )
    await session.commit()
    if complete:
        queue.wake.set()
    return {"done": done, "complete": complete}


# -- comparing folders ----------------------------------------------------------------------------


class CompareIn(BaseModel):
    path: str = Field("/", max_length=4000)
    folder_id: uuid.UUID
    subfolders: bool = True
    by: Literal["size", "time"] = "size"


COMPARED = 5000
# Servers keep times in whole seconds, FAT in two, and a listing of FTP sometimes in minutes
SLACK_S = 60


@router.post("/{cid}/compare")
async def compare(cid: str, body: CompareIn, user: Me, session: Session, settings: Cfg) -> dict:
    """What is different between a folder on the server and one in Files. A folder that is
    missing on one side is one line; what is in it is not listed separately."""
    c = await _get(session, settings, user, cid)
    _path(c, body.path)
    await session.commit()
    vfs = IdVfs(settings, user.id, writable=False)
    items: list[dict] = []
    same = seen = 0
    truncated = False
    todo: list[tuple[str, str, uuid.UUID]] = [("", extern.clean(body.path), body.folder_id)]
    try:
        async with extern.pool.get(user.id, c) as b:
            await _remember(session, user, c, b)
            while todo:
                rel, path, folder = todo.pop(0)
                remote = {e.name: e for e in await b.list(_path(c, path))}
                local = {e.name: e for e in await vfs.children(folder)}
                seen += len(remote) + len(local)
                for name in sorted({*remote, *local}, key=str.casefold):
                    r, n = remote.get(name), local.get(name)
                    where = posixpath.join(rel, name)
                    state = newer = None
                    if r is None:
                        state = "files"
                    elif n is None:
                        state = "server"
                    elif r.is_dir != n.is_dir:
                        state = "kind"
                    elif r.is_dir:
                        if body.subfolders and len(where.split("/")) < queue.MAX_DEPTH:
                            todo.append((where, posixpath.join(path, name), n.id))
                        continue
                    else:
                        gap = (r.mtime - n.mtime).total_seconds() if r.mtime else 0.0
                        if abs(gap) > SLACK_S:
                            newer = "server" if gap > 0 else "files"
                        if r.size != n.size or (body.by == "time" and newer):
                            state = "different"
                    if state is None:
                        same += 1
                        continue
                    if len(items) >= COMPARED:
                        truncated = True
                        break
                    items.append(
                        {
                            "path": where,
                            "is_dir": (r or n).is_dir,  # type: ignore[union-attr]
                            "state": state,
                            "newer": newer,
                            "server": r and r.public(),
                            "files": n and {"size": n.size, "mtime": n.mtime.isoformat()},
                            "remote_dir": path,
                            "folder_id": str(folder),
                            "node_id": str(n.id) if n else None,
                        }
                    )
                if truncated or seen > 200_000:
                    truncated = True
                    break
    except ExternError as e:
        raise _fail(e) from None
    except VfsError as e:
        raise _vfs_fail(e) from None
    return {"items": items, "same": same, "truncated": truncated, "readonly": c.readonly}


# -- permissions --------------------------------------------------------------------------------


class ChmodIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=1000)
    mode: str = Field(pattern=r"^[0-7]{3}$")
    recursive: bool = False
    # Which of the things in a folder get it (the chosen items always do)
    only: Literal["all", "files", "folders"] = "all"


@router.post("/{cid}/chmod")
async def chmod(cid: str, body: ChmodIn, user: Me, session: Session, settings: Cfg) -> dict:
    c = await _get(session, settings, user, cid)
    _writable(c)
    mode = int(body.mode, 8)
    changed = 0
    todo = [(_path(c, p), 0) for p in body.paths]
    await session.commit()
    try:
        async with extern.pool.get(user.id, c) as b:
            if not b.can_chmod:
                raise ExternError("unsupported", "chmod")
            later: list[str] = []
            while todo:
                where, depth = todo.pop()
                entry = await b.stat(where)
                if depth == 0 or body.only == "all" or (body.only == "folders") == entry.is_dir:
                    changed += 1
                    if changed > queue.MAX_ITEMS:
                        raise ExternError("too_many_items")
                    if entry.is_dir and body.recursive:
                        later.append(where)  # after its content: it may close the folder
                    else:
                        await b.chmod(where, mode)
                if entry.is_dir and body.recursive and depth < queue.MAX_DEPTH:
                    todo += [
                        (posixpath.join(where, child.name), depth + 1)
                        for child in await b.list(where)
                    ]
            for where in reversed(later):
                await b.chmod(where, mode)
    except ExternError as e:
        raise _fail(e) from None
    return {"changed": changed}


# -- FileZilla ------------------------------------------------------------------------------------


@router.post("/import/filezilla")
async def import_filezilla(request: Request, user: Me, session: Session, settings: Cfg) -> dict:
    """The site manager of FileZilla (File → Export, or sitemanager.xml) as the body. Existing
    connections with the same server and user stay as they are."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > filezilla.MAX_BYTES:
            raise fail(413, "extern_filezilla", "Dit is geen bestand met sites van FileZilla")
    try:
        sites = await anyio.to_thread.run_sync(filezilla.read, bytes(data))
    except ValueError:
        raise fail(422, "extern_filezilla", "Dit is geen bestand met sites van FileZilla") from None
    have = {
        (c.kind, c.host.lower(), c.port, c.username)
        for c in await extern.connections(session, settings, user.id)
    }
    added, skipped = [], []
    for site in sites:
        reason = site.problem
        if not reason:
            key = (site.data["kind"], site.data["host"].lower(), site.data["port"],
                   site.data["username"])  # fmt: skip
            if key in have:
                reason = "exists"
            else:
                try:
                    await _allowed_site(site.data, user)
                    await extern.save(session, settings, user.id, dict(site.data))
                    have.add(key)
                except ExternError as e:
                    reason = e.code
        if reason:
            skipped.append({"name": site.name, "reason": reason})
        else:
            added.append({"name": site.name, "password": bool(site.data["password"])})
    return {"added": added, "skipped": skipped}


async def _allowed_site(data: dict, user) -> None:
    c = extern.Connection(id="check", **data)
    c.allow_lan = user.role == "admin"
    await extern.guard(c)
