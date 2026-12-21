"""Admin → Disk management (plugin `schijfbeheer`, docs/disk-management.md). Admins only.

Phase A reads only; nothing here changes a disk, a pool or a container.

GET  /api/v1/schijfbeheer/status     the settings (without the token secret) and whether the
                                     plugin is configured
POST /api/v1/schijfbeheer/test       {version, nodes}: does the connection with the token work?
GET  /api/v1/schijfbeheer/overview   per node: disks, ZFS pools, storages and the mount points
                                     of the containers (cached 15 s; ?fresh=true reads again)
GET  /api/v1/schijfbeheer/nodes/{node}/pools/{pool}   state, vdev tree with error counters,
                                     scan line and last scrub of one ZFS pool
GET  /api/v1/schijfbeheer/nodes/{node}/smart?disk=/dev/sdX   SMART attributes or text
POST /api/v1/schijfbeheer/check      the hourly check now: open problems (and notifications)
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app import errors, plugins, vertaal
from app.db import Session
from app.schijfbeheer import monitor, proxmox
from app.security import AdminUser

PLUGIN = "schijfbeheer"

router = APIRouter(
    prefix="/api/v1/schijfbeheer", tags=["schijfbeheer"], dependencies=[Depends(vertaal.taal)]
)


def _fail(e: proxmox.PveError) -> Exception:
    return errors.fail(e.status, e.code, e.message, **e.params)


async def _target(session) -> proxmox.Target:
    state = await plugins.read(session, fresh=True)
    return proxmox.target(plugins.options_of(state, PLUGIN))


@router.get("/status")
async def status(_: AdminUser, session: Session) -> dict[str, Any]:
    t = await _target(session)
    return {
        "configured": t.ready,
        "url": t.url,
        "token_id": t.token_id,
        "has_secret": bool(t.secret),
        "fingerprint": t.fingerprint,
        # Phase A: this plugin never changes anything
        "writes": False,
        "monitor": _monitor(await monitor.read_state(session)),
    }


def _monitor(state: dict[str, Any]) -> dict[str, Any]:
    opened = state.get("open") or {}
    return {
        "checked_at": state.get("checked_at"),
        "error": state.get("error"),
        "error_code": state.get("error_code"),
        "problems": [{"key": k, **v} for k, v in sorted(opened.items())],
    }


@router.post("/test")
async def test(_: AdminUser, session: Session) -> dict[str, Any]:
    try:
        return {"ok": True, **await proxmox.test(await _target(session))}
    except proxmox.PveError as e:
        raise _fail(e) from None


@router.get("/overview")
async def overview(
    _: AdminUser, session: Session, fresh: Annotated[bool, Query()] = False
) -> dict[str, Any]:
    try:
        return await proxmox.overview(await _target(session), fresh=fresh)
    except proxmox.PveError as e:
        raise _fail(e) from None


@router.get("/nodes/{node}/pools/{pool}")
async def pool(_: AdminUser, session: Session, node: str, pool: str) -> dict[str, Any]:
    try:
        return await proxmox.read_pool(await _target(session), node, pool)
    except proxmox.PveError as e:
        raise _fail(e) from None


@router.get("/nodes/{node}/smart")
async def smart(
    _: AdminUser, session: Session, node: str, disk: Annotated[str, Query(max_length=200)]
) -> dict[str, Any]:
    try:
        return await proxmox.read_smart(await _target(session), node, disk)
    except proxmox.PveError as e:
        raise _fail(e) from None


@router.post("/check")
async def check_now(_: AdminUser, session: Session) -> dict[str, Any]:
    t = await _target(session)
    try:
        proxmox.check(t)
    except proxmox.PveError as e:
        raise _fail(e) from None
    return _monitor(await monitor.check(session, t))
