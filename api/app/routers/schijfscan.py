"""The disk of the server in Disk usage (plugin `schijfgebruik`; app/schijfscan.py,
docs/schijfgebruik.md). Administrators only. Nothing here writes to or removes from a disk that
is looked at; the only files it keeps are the scan files of other machines.

    GET    /api/v1/schijfgebruik/server?root=&path=&sort=&desc=&offset=  → one folder
    POST   /api/v1/schijfgebruik/server/lees   {root, path, cross}       → start reading
    POST   /api/v1/schijfgebruik/server/stop                             → stop reading
    GET    /api/v1/schijfgebruik/server/lijst?root=&path=&soort=         → largest, newest, ...
    GET    /api/v1/schijfgebruik/server/statistiek?root=&path=           → per extension, year
    GET    /api/v1/schijfgebruik/server/zoeken?root=&path=&q=&mode=&wat= → by name
    GET    /api/v1/schijfgebruik/server/schijven                         → the mounted disks
    GET    /api/v1/schijfgebruik/server/scans                            → the scan files
    POST   /api/v1/schijfgebruik/server/scans?name=                      → add one (the body)
    DELETE /api/v1/schijfgebruik/server/scans/{id}
    GET    /api/v1/schijfgebruik/server/script                           → writes a scan file

A folder is read once (`lees`) into a tree in memory; every other call only looks in that tree.
`root` is one of the roots in the answer of GET, `path` the folder below it."""

from __future__ import annotations

import json
import os
import posixpath
import re
import secrets
import shutil
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from app import plugins, schijflezer
from app import schijfscan as S
from app.config import Settings, get_settings
from app.errors import fail
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/schijfgebruik/server", tags=["schijfgebruik"])
PLUGIN = "schijfgebruik"
SCAN_BYTES = 256 * 1024 * 1024
SCANS = 20
SCRIPT = "hcx-diskscan.py"
_ID = re.compile(r"^[0-9a-f]{12}$")
Config = Annotated[Settings, Depends(get_settings)]
Sort = Literal["name", "size", "bytes", "files", "dirs", "modified", "owner"]
Listed = Literal["largest", "newest", "oldest", "linked", "sparse", "broken"]


def options() -> dict[str, Any]:
    return plugins.options_of(plugins.current(), PLUGIN)


def _not_found():
    return fail(404, "not_found", "Niet gevonden")


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat()


# --- scan files of other machines -----------------------------------------------------------------


def _store(settings: Settings) -> Path:
    folder = plugins.state_dir(settings, PLUGIN) / "scans"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _scans(settings: Settings) -> list[dict[str, Any]]:
    found = []
    for path in _store(settings).glob("*.json"):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict) and _ID.match(str(meta.get("id"))):
            found.append(meta)
    return sorted(found, key=lambda m: str(m.get("added")), reverse=True)


def _scan(settings: Settings, scan_id: str) -> dict[str, Any] | None:
    if not _ID.match(scan_id):
        return None
    return next((m for m in _scans(settings) if m["id"] == scan_id), None)


# --- where a request points -----------------------------------------------------------------------


@dataclass
class Place:
    root: str
    space: str  # "disk", or the root of a scan file
    base: str  # the folder of the root
    full: str  # the folder that is asked for
    file: Path | None = None  # the scan file

    @property
    def target(self) -> str:
        """What a read of this place reads: a scan file is always read whole."""
        return self.base if self.file is not None else self.full


def _roots(settings: Settings) -> list[dict[str, Any]]:
    found = [
        {"id": i, "path": S.shown(p), "kind": "extra" if i.startswith("extra") else i, "name": ""}
        for i, p in S.roots(settings, str(options().get("extra_roots") or "")).items()
    ]
    for m in _scans(settings):
        found.append({"id": f"s-{m['id']}", "path": m["path"], "kind": "scan", "name": m["name"]})
    return found


def _resolve(settings: Settings, root: str, path: str) -> Place:
    if root.startswith("s-"):
        meta = _scan(settings, root[2:])
        if meta is None:
            raise S.NotAllowed
        base = str(meta["path"])
        full = posixpath.normpath(posixpath.join(base, path.strip("/")))
        if not S.within(base, full):
            raise S.NotAllowed
        return Place(root, root, base, full, _store(settings) / f"{meta['id']}.scan")
    base = S.roots(settings, str(options().get("extra_roots") or "")).get(root)
    if base is None:
        raise S.NotAllowed
    return Place(root, "disk", base, S.inside(base, path))


async def _place(settings: Settings, root: str, path: str) -> Place:
    try:
        return await anyio.to_thread.run_sync(_resolve, settings, root, path)
    except S.NotAllowed:
        raise _not_found() from None


def _locate(place: Place, full: str) -> dict[str, str]:
    """How the web app opens a folder: below the root that is shown when it lies there, else from
    the system disk."""
    if S.within(place.base, full):
        return {"root": place.root, "path": S.shown(S.below(place.base, full))}
    return {"root": "system", "path": S.shown(full.lstrip("/"))}


def _job(place: Place) -> dict[str, Any] | None:
    job = S.jobs.running()
    if job is None:
        return None
    # `here`: this read will also show the folder that is asked for
    return {**job.state(), "here": job.space == place.space and S.within(job.path, place.full)}


def _tree(place: Place) -> tuple[S.Tree, S.Dir]:
    found = S.jobs.cover(place.space, place.full)
    if found is None:
        raise fail(409, "disk_not_read", "Deze map is nog niet gelezen")
    return found


# --- looking -------------------------------------------------------------------------------------


@router.get("")
async def folder(
    admin: AdminUser,
    settings: Config,
    root: Annotated[str, Query(max_length=40)] = "data",
    path: Annotated[str, Query(max_length=4000)] = "",
    sort: Sort = "size",
    desc: bool = True,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> dict[str, Any]:
    """One folder as it was read. `state` says whether there is something to show: ready, reading
    (a read that covers it is running) or unread (start one with POST lees)."""
    place = await _place(settings, root, path)
    out: dict[str, Any] = {
        "roots": await anyio.to_thread.run_sync(_roots, settings),
        "root": root,
        "path": S.shown(S.below(place.base, place.full)),
        "full": S.shown(place.full),
        "job": _job(place),
        "error": "",
    }
    found = S.jobs.cover(place.space, place.full)
    if found is None:
        out["state"] = "reading" if out["job"] and out["job"]["here"] else "unread"
        last = S.jobs.job
        if (
            last is not None
            and last.done
            and (last.space, last.path)
            == (
                place.space,
                place.target,
            )
        ):
            out["error"] = last.error
        return out
    tree, d = found
    out.update(await anyio.to_thread.run_sync(tree.view, d, sort, desc, offset))
    out["state"] = "ready"
    out["read"] = {
        **_locate(place, tree.path),
        "full": S.shown(tree.path),
        "at": _iso(tree.at),
        "seconds": round(tree.seconds, 1),
        "complete": tree.complete,
        "reason": tree.reason,
        "floor": tree.floor,
        "cross": tree.cross,
        "source": tree.source,
        "host": tree.host,
    }
    out["unreadable"] = [
        {**_locate(place, p), "full": p} for p in tree.unreadable(place.full)[:100]
    ]
    out["disk"] = None
    if place.file is None:
        try:
            disk = await anyio.to_thread.run_sync(shutil.disk_usage, place.full)
            out["disk"] = {"total": disk.total, "used": disk.used, "free": disk.free}
        except OSError:
            pass
    return out


class ReadIn(BaseModel):
    root: str = Field("data", max_length=40)
    path: str = Field("", max_length=4000)
    # Also read the other disks that are mounted below the folder
    cross: bool = False


@router.post("/lees")
async def read(body: ReadIn, admin: AdminUser, settings: Config) -> dict[str, Any]:
    """Starts reading a folder (or reading it again). One read runs at a time."""
    place = await _place(settings, body.root, body.path)
    stop = threading.Event()
    if place.file is not None:
        try:
            stream = await anyio.to_thread.run_sync(open, place.file, "rb")
        except OSError:
            raise _not_found() from None
        worker: S.Reader | S.Loader = S.Loader(stream, stop)
    else:
        chosen = options()
        try:
            minutes = max(0.0, float(chosen.get("scan_minutes") or 0))
        except (TypeError, ValueError):
            minutes = 30.0
        mounts = {m["path"]: m["type"] for m in await anyio.to_thread.run_sync(S.mount_table)}
        if S.fs_of(mounts, place.full) in S.PSEUDO:
            raise fail(
                409,
                "disk_not_a_disk",
                "Dit is geen schijf maar een venster op het systeem zelf (zoals /proc en /sys): "
                "hier valt niets te lezen",
            )
        worker = S.Reader(
            place.full,
            stop,
            minutes * 60,
            S.skipper(str(chosen.get("exclude") or "")),
            body.cross,
            mounts=mounts,
        )
    note = _locate(place, place.target)
    try:
        job = S.jobs.start(place.space, place.target, worker, note)
    except S.Busy:
        if place.file is not None:
            await anyio.to_thread.run_sync(worker.stream.close)  # type: ignore[union-attr]
        raise fail(
            409, "disk_scan_busy", "Er wordt al een schijf gelezen; probeer zo meteen opnieuw"
        ) from None
    return {"job": {**job.state(), "here": True}}


@router.post("/stop")
async def stop_reading(admin: AdminUser) -> dict[str, Any]:
    S.jobs.halt()
    return {}


@router.get("/lijst")
async def listed(
    admin: AdminUser,
    settings: Config,
    root: Annotated[str, Query(max_length=40)] = "data",
    path: Annotated[str, Query(max_length=4000)] = "",
    soort: Listed = "largest",
) -> dict[str, Any]:
    """A list over everything that was read with this folder: the largest, newest or oldest
    files, files with several hard links, sparse files, or broken symbolic links."""
    place = await _place(settings, root, path)
    tree, _ = _tree(place)
    items = await anyio.to_thread.run_sync(tree.listed, soort)
    return {
        "of": {**_locate(place, tree.path), "full": S.shown(tree.path)},
        "items": [{**x, "at": _locate(place, x["folder"])} for x in items],
    }


@router.get("/statistiek")
async def statistics(
    admin: AdminUser,
    settings: Config,
    root: Annotated[str, Query(max_length=40)] = "data",
    path: Annotated[str, Query(max_length=4000)] = "",
) -> dict[str, Any]:
    """The numbers over everything that was read with this folder: per extension, per year and
    month of the last change, and per size."""
    place = await _place(settings, root, path)
    tree, _ = _tree(place)
    out = await anyio.to_thread.run_sync(tree.statistics)
    out["of"] = {**_locate(place, tree.path), "full": S.shown(tree.path)}
    return out


@router.get("/zoeken")
async def search(
    admin: AdminUser,
    settings: Config,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    root: Annotated[str, Query(max_length=40)] = "data",
    path: Annotated[str, Query(max_length=4000)] = "",
    mode: Literal["contains", "starts", "exact", "glob"] = "contains",
    wat: Literal["all", "files", "dirs"] = "all",
) -> dict[str, Any]:
    """Files and folders at or below this folder by name; the largest first."""
    place = await _place(settings, root, path)
    tree, d = _tree(place)
    items, count, whole = await anyio.to_thread.run_sync(
        tree.search, d, place.full, S.matcher(q, mode), wat
    )
    return {
        "items": [{**x, "at": _locate(place, x["folder"])} for x in items],
        "count": count,
        "whole": whole,
        "floor": tree.floor,
    }


@router.get("/schijven")
async def mounted(admin: AdminUser, settings: Config) -> dict[str, Any]:
    """The disks that are mounted on this server, with how full they are."""
    known = await anyio.to_thread.run_sync(
        S.roots, settings, str(options().get("extra_roots") or "")
    )
    ordered = sorted(known.items(), key=lambda x: (x[0] == "system", -len(x[1])))
    out = []
    for disk in await anyio.to_thread.run_sync(S.disks):
        at = next(((i, base) for i, base in ordered if S.within(base, disk["path"])), None)
        out.append(
            {
                **disk,
                "at": {"root": at[0], "path": S.below(at[1], disk["path"])} if at else None,
            }
        )
    return {"disks": out}


# --- scan files -----------------------------------------------------------------------------------


@router.get("/scans")
async def scan_files(admin: AdminUser, settings: Config) -> dict[str, Any]:
    return {"items": await anyio.to_thread.run_sync(_scans, settings), "max": SCANS}


@router.post("/scans", status_code=201)
async def add_scan_file(
    request: Request,
    admin: AdminUser,
    settings: Config,
    name: Annotated[str, Query(max_length=200)] = "",
) -> dict[str, Any]:
    """Keeps a scan file that was made on another machine (app/schijflezer.py or QDirStat). The
    body is the file. Reading it happens as for a folder: GET with root `s-<id>`."""
    store = await anyio.to_thread.run_sync(_store, settings)
    if len(await anyio.to_thread.run_sync(_scans, settings)) >= SCANS:
        raise fail(
            409,
            "disk_scan_files_full",
            f"Er staan al {SCANS} leesbestanden; verwijder er eerst een",
            max=SCANS,
        )
    scan_id = secrets.token_hex(6)
    tmp, target = store / f"{scan_id}.part", store / f"{scan_id}.scan"
    size = 0
    try:
        async with await anyio.open_file(tmp, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > SCAN_BYTES:
                    limit = SCAN_BYTES // (1024 * 1024)
                    raise fail(413, "too_large", f"Te groot (hooguit {limit} MB)")
                await f.write(chunk)
        try:
            top, host = await anyio.to_thread.run_sync(S.head, tmp)
        except S.Unknown:
            raise fail(
                422,
                "disk_scan_file",
                "Dit is geen leesbestand (gemaakt met het script of met QDirStat)",
            ) from None
        meta = {
            "id": scan_id,
            "name": (name.strip() or host or "scan")[:200],
            "host": host,
            "path": top,
            "bytes": size,
            "added": datetime.now(UTC).isoformat(),
        }
        await anyio.to_thread.run_sync(os.replace, tmp, target)
        await anyio.Path(store / f"{scan_id}.json").write_text(json.dumps(meta), encoding="utf-8")
    finally:
        await anyio.Path(tmp).unlink(missing_ok=True)
    return {**meta, "root": f"s-{scan_id}"}


@router.delete("/scans/{scan_id}", status_code=204)
async def remove_scan_file(scan_id: str, admin: AdminUser, settings: Config) -> Response:
    if await anyio.to_thread.run_sync(_scan, settings, scan_id) is None:
        raise _not_found()
    job = S.jobs.running()
    if job is not None and job.space == f"s-{scan_id}":
        job.stop.set()
    store = await anyio.to_thread.run_sync(_store, settings)
    for suffix in ("json", "scan"):
        await anyio.Path(store / f"{scan_id}.{suffix}").unlink(missing_ok=True)
    S.jobs.forget(f"s-{scan_id}")
    return Response(status_code=204)


@router.get("/script")
async def script(admin: AdminUser) -> Response:
    """The script that writes a scan file on another machine (Python 3.6 or newer, nothing else)."""
    source = await anyio.Path(schijflezer.__file__).read_text(encoding="utf-8")
    return Response(
        source,
        media_type="text/x-python; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{SCRIPT}"'},
    )
