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

Phase B (only with the plugin option "allow_writes" on; app/schijfbeheer/changes.py):

POST /api/v1/schijfbeheer/plan/mount  {node, vmid, storage, size_gib, path, backup}: dry run
POST /api/v1/schijfbeheer/plan/grow   {node, vmid, key, add_gib}: dry run
POST /api/v1/schijfbeheer/plan/pool   {node, name, devices[], raidlevel, ashift, compression,
                                     add_storage}: dry run
     A plan changes nothing: the command, warnings, what to type, and a signed plan (10 min).
POST /api/v1/schijfbeheer/apply      {plan, confirm[], password}: runs a plan, after checking it
                                     again on a fresh overview; logged in the security log

Phase C (ZFS through ClusterForge; app/schijfbeheer/cf.py, zfs.py, snapshots.py):

GET  /api/v1/schijfbeheer/zfs/hosts                the Proxmox hosts ClusterForge has an agent on
GET  /api/v1/schijfbeheer/zfs/nodes/{node}         pools with devices, datasets, snapshots, ARC
POST /api/v1/schijfbeheer/zfs/nodes/{node}/plan    {action, params}: dry run in ClusterForge;
                                                   /apply runs it (same confirmation + password)
GET  /api/v1/schijfbeheer/snapshot-schedules       periodic snapshots
POST /api/v1/schijfbeheer/snapshot-schedules       {node, dataset, every, keep, recursive, password}
DELETE /api/v1/schijfbeheer/snapshot-schedules/{id}
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app import errors, plugins, securitylog, vertaal
from app.config import Settings, get_settings
from app.db import Session
from app.schijfbeheer import cf, changes, monitor, proxmox, snapshots, zfs
from app.security import AdminUser, check_password, client_ip, login_limiter

Settings_ = Annotated[Settings, Depends(get_settings)]

PLUGIN = "schijfbeheer"

router = APIRouter(
    prefix="/api/v1/schijfbeheer", tags=["schijfbeheer"], dependencies=[Depends(vertaal.taal)]
)


def _fail(e: proxmox.PveError) -> Exception:
    return errors.fail(e.status, e.code, e.message, **e.params)


async def _options(session) -> dict[str, Any]:
    state = await plugins.read(session, fresh=True)
    return plugins.options_of(state, PLUGIN)


async def _target(session) -> proxmox.Target:
    return proxmox.target(await _options(session))


def _writes(options: dict[str, Any]) -> bool:
    return options.get("allow_writes") in (True, 1, "1", "true", "on")


@router.get("/status")
async def status(_: AdminUser, session: Session) -> dict[str, Any]:
    options = await _options(session)
    t = proxmox.target(options)
    return {
        "configured": t.ready,
        "url": t.url,
        "token_id": t.token_id,
        "has_secret": bool(t.secret),
        "fingerprint": t.fingerprint,
        # Phase B: changes only with the plugin option "allow_writes" on
        "writes": _writes(options),
        "monitor": _monitor(await monitor.read_state(session)),
        "cf": {"configured": cf.target(options).ready, "url": cf.target(options).url},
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


# --- phase B: changes ------------------------------------------------------------------------


class MountIn(BaseModel):
    node: str = Field(max_length=64)
    vmid: int = Field(ge=100, le=999_999_999)
    storage: str = Field(max_length=100)
    size_gib: int
    path: str = Field(max_length=200)
    backup: bool = False


class GrowIn(BaseModel):
    node: str = Field(max_length=64)
    vmid: int = Field(ge=100, le=999_999_999)
    key: str = Field(max_length=10)
    add_gib: int


class PoolIn(BaseModel):
    node: str = Field(max_length=64)
    name: str = Field(max_length=63)
    devices: list[str] = Field(max_length=64)
    raidlevel: str = Field(max_length=10)
    ashift: int = 12
    compression: str = Field(default="lz4", max_length=10)
    add_storage: bool = True


class ApplyIn(BaseModel):
    plan: str = Field(max_length=8000)
    confirm: list[str] = Field(max_length=64)
    password: str = Field(max_length=1000)


async def _writable(session) -> proxmox.Target:
    options = await _options(session)
    if not _writes(options):
        raise errors.fail(
            403,
            "schijfbeheer_writes_off",
            'Wijzigingen staan uit: zet "Wijzigingen toestaan" aan bij de plugin Schijfbeheer',
        )
    return proxmox.target(options)


async def _plan(session, settings: Settings, make) -> dict[str, Any]:
    t = await _writable(session)
    try:
        overview = await proxmox.overview(t, fresh=True)
        return make(overview).public(settings)
    except proxmox.PveError as e:
        raise _fail(e) from None


@router.post("/plan/mount")
async def plan_mount(
    body: MountIn, _: AdminUser, session: Session, settings: Settings_
) -> dict[str, Any]:
    return await _plan(
        session,
        settings,
        lambda o: changes.plan_mount(
            o, body.node, body.vmid, body.storage, body.size_gib, body.path, body.backup
        ),
    )


@router.post("/plan/grow")
async def plan_grow(
    body: GrowIn, _: AdminUser, session: Session, settings: Settings_
) -> dict[str, Any]:
    return await _plan(
        session,
        settings,
        lambda o: changes.plan_grow(o, body.node, body.vmid, body.key, body.add_gib),
    )


@router.post("/plan/pool")
async def plan_pool(
    body: PoolIn, _: AdminUser, session: Session, settings: Settings_
) -> dict[str, Any]:
    return await _plan(
        session,
        settings,
        lambda o: changes.plan_pool(
            o,
            body.node,
            body.name,
            body.devices,
            body.raidlevel,
            body.ashift,
            body.compression,
            body.add_storage,
        ),
    )


@router.post("/apply")
async def apply(
    body: ApplyIn, request: Request, admin: AdminUser, session: Session, settings: Settings_
) -> dict[str, Any]:
    t = await _writable(session)
    try:
        plan = changes.unsign(settings, body.plan)
    except proxmox.PveError as e:
        raise _fail(e) from None
    if not changes.confirmed(plan["confirm"], body.confirm):
        raise errors.fail(
            422,
            "schijfbeheer_confirm",
            "De bevestiging klopt niet: typ precies wat er gevraagd wordt",
        )
    ip = client_ip(request)
    key = f"schijfbeheer:{admin.id}"
    login_limiter.refuse(key)
    if not await check_password(admin.password_hash, body.password):
        login_limiter.add(key)
        raise errors.fail(401, "schijfbeheer_password", "Je wachtwoord klopt niet")
    admin_id, email = admin.id, admin.email
    try:
        if plan.get("kind") == "zfs":
            result = await zfs.apply(cf.target(await _options(session)), plan)
        else:
            result = await changes.apply(t, plan)
    except proxmox.PveError as e:
        await securitylog.record(
            session,
            "disk_change",
            user_id=admin_id,
            email=email,
            ip=ip,
            detail=f"FAILED {plan['command']} ({e.code})",
        )
        raise _fail(e) from None
    await securitylog.record(
        session, "disk_change", user_id=admin_id, email=email, ip=ip, detail=plan["command"]
    )
    return result


# --- phase C: ZFS through ClusterForge -------------------------------------------------------


def _cf_target(options: dict[str, Any]) -> cf.CfTarget:
    return cf.target(options)


@router.get("/zfs/hosts")
async def zfs_hosts(_: AdminUser, session: Session) -> dict[str, Any]:
    try:
        return {"hosts": await cf.hosts(_cf_target(await _options(session)))}
    except proxmox.PveError as e:
        raise _fail(e) from None


@router.get("/zfs/nodes/{node}")
async def zfs_state(_: AdminUser, session: Session, node: str) -> dict[str, Any]:
    try:
        return await cf.state(_cf_target(await _options(session)), node)
    except proxmox.PveError as e:
        raise _fail(e) from None


class ZfsPlanIn(BaseModel):
    action: str = Field(max_length=40)
    params: dict[str, Any] = Field(default_factory=dict)


@router.post("/zfs/nodes/{node}/plan")
async def zfs_plan(
    node: str, body: ZfsPlanIn, _: AdminUser, session: Session, settings: Settings_
) -> dict[str, Any]:
    await _writable(session)
    try:
        return await zfs.plan(
            _cf_target(await _options(session)), settings, node, body.action, body.params
        )
    except proxmox.PveError as e:
        raise _fail(e) from None


class ScheduleIn(BaseModel):
    node: str = Field(max_length=64)
    dataset: str = Field(max_length=300)
    every: str = Field(max_length=10)
    keep: int
    recursive: bool = False
    password: str = Field(max_length=1000)


@router.get("/snapshot-schedules")
async def schedules(_: AdminUser, session: Session) -> dict[str, Any]:
    return {"schedules": await snapshots.read(session)}


@router.post("/snapshot-schedules", status_code=201)
async def add_schedule(
    body: ScheduleIn, request: Request, admin: AdminUser, session: Session
) -> dict[str, Any]:
    await _writable(session)
    if not _cf_target(await _options(session)).ready:
        raise _fail(
            cf.PveError(
                "schijfbeheer_cf_not_configured",
                "Vul eerst het adres en het API-token van ClusterForge in "
                "(Beheer → Plugins → Schijfbeheer)",
                409,
            )
        )
    key = f"schijfbeheer:{admin.id}"
    login_limiter.refuse(key)
    if not await check_password(admin.password_hash, body.password):
        login_limiter.add(key)
        raise errors.fail(401, "schijfbeheer_password", "Je wachtwoord klopt niet")
    admin_id, email, ip = admin.id, admin.email, client_ip(request)
    try:
        s = await snapshots.add(
            session, body.node, body.dataset, body.every, body.keep, body.recursive
        )
    except proxmox.PveError as e:
        raise _fail(e) from None
    await securitylog.record(
        session,
        "disk_change",
        user_id=admin_id,
        email=email,
        ip=ip,
        detail=f"snapshot schedule {s['node']}:{s['dataset']} {s['every']} keep {s['keep']}",
    )
    return s


@router.delete("/snapshot-schedules/{schedule_id}", status_code=204)
async def remove_schedule(
    schedule_id: str, request: Request, admin: AdminUser, session: Session
) -> None:
    admin_id, email, ip = admin.id, admin.email, client_ip(request)
    try:
        s = await snapshots.remove(session, schedule_id)
    except proxmox.PveError as e:
        raise _fail(e) from None
    await securitylog.record(
        session,
        "disk_change",
        user_id=admin_id,
        email=email,
        ip=ip,
        detail=f"snapshot schedule removed {s['node']}:{s['dataset']} {s['every']}",
    )
