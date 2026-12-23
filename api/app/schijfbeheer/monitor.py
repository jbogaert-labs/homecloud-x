"""The hourly check of disk management (plugin schijfbeheer, docs/disk-management.md).

Every hour (and a minute after the start) one node of the platform reads the Proxmox overview and
the status of every ZFS pool, and turns it into problems:

- disk_failed   SMART health of a disk is not PASSED/OK (and not UNKNOWN)
- disk_worn     an SSD has less than WORN_LEFT % of its life left
- pool_state    a ZFS pool is not ONLINE (DEGRADED, FAULTED, …)
- pool_full     a ZFS pool is FULL_PCT % full or more (ZFS slows down near the top)
- scrub_old     the last scrub of a pool ended more than SCRUB_DAYS days ago
- node_offline  a Proxmox node is offline

A new problem gives a notification (kind disk_health, state open) to every admin, once; a problem
that is gone gives "solved" (state resolved). The open problems are kept in the setting
STATE, so a restart does not repeat them. When Proxmox cannot be read at all, the problems stay
as they were and the error is kept for the page; that is not a disk problem.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins, singleton
from app.config import Settings
from app.db import get_engine
from app.models import Setting, User
from app.schijfbeheer import proxmox

log = logging.getLogger(__name__)

PLUGIN = "schijfbeheer"
STATE = "schijfbeheer_monitor"
ROUND_S = 3600.0
START_S = 60.0
WORN_LEFT = 10
FULL_PCT = 80
SCRUB_DAYS = 35
LINK = "/beheer/schijfbeheer"


def problems(
    overview: dict[str, Any],
    details: dict[tuple[str, str], dict[str, Any]],
    now: datetime,
) -> dict[str, dict[str, Any]]:
    """The problems in an overview (and the pool details per (node, pool)), by a stable key."""
    out: dict[str, dict[str, Any]] = {}

    def add(key: str, problem: str, node: str, item: str, value: Any) -> None:
        out[key] = {"problem": problem, "node": node, "item": item, "value": str(value)}

    for n in overview.get("nodes", []):
        node = n["node"]
        if not n["online"]:
            add(f"node:{node}", "node_offline", node, node, "")
            continue
        for d in n["disks"]:
            ident = d["serial"] or d["devpath"]
            label = d["devpath"] + (f" ({d['serial']})" if d["serial"] else "")
            if proxmox_health_bad(d["health"]):
                add(f"disk:{node}:{ident}:health", "disk_failed", node, label, d["health"])
            if d["life_left"] is not None and d["life_left"] < WORN_LEFT:
                add(f"disk:{node}:{ident}:worn", "disk_worn", node, label, d["life_left"])
        for p in n["pools"]:
            name = p["name"]
            if p["health"].upper() != "ONLINE":
                add(f"pool:{node}:{name}:state", "pool_state", node, name, p["health"])
            if p["size"] and p["alloc"] is not None:
                pct = round(p["alloc"] * 100 / p["size"])
                if pct >= FULL_PCT:
                    add(f"pool:{node}:{name}:full", "pool_full", node, name, pct)
            detail = details.get((node, name))
            if detail and detail.get("last_scrub") and not detail.get("scrubbing"):
                days = (now - datetime.fromisoformat(detail["last_scrub"])).days
                if days > SCRUB_DAYS:
                    add(f"pool:{node}:{name}:scrub", "scrub_old", node, name, days)
    return out


def proxmox_health_bad(health: str) -> bool:
    return health.upper() not in ("PASSED", "OK", "UNKNOWN", "")


async def read_state(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, STATE, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _write_state(session: AsyncSession, value: dict[str, Any]) -> None:
    row = await session.get(Setting, STATE, populate_existing=True)
    if row is None:
        session.add(Setting(key=STATE, value=value))
    else:
        row.value = value
    await session.commit()


async def _details(t: proxmox.Target, overview: dict[str, Any]) -> dict[tuple[str, str], Any]:
    out: dict[tuple[str, str], Any] = {}
    for n in overview["nodes"]:
        for p in n["pools"] if n["online"] else []:
            try:
                out[(n["node"], p["name"])] = await proxmox.read_pool(t, n["node"], p["name"])
            except proxmox.PveError as e:
                log.info("schijfbeheer: pool %s/%s not readable (%s)", n["node"], p["name"], e.code)
    return out


async def check(session: AsyncSession, t: proxmox.Target) -> dict[str, Any]:
    """One round: read, compare with the open problems, notify what changed, store."""
    from app import notify

    before = await read_state(session)
    opened: dict[str, Any] = dict(before.get("open") or {})
    now = datetime.now(UTC)
    try:
        overview = await proxmox.overview(t, fresh=True)
        found = problems(overview, await _details(t, overview), now)
    except proxmox.PveError as e:
        state = {**before, "checked_at": now.isoformat(), "error": e.message, "error_code": e.code}
        await _write_state(session, state)
        return state
    admins = list(await session.scalars(select(User.id).where(User.role == "admin")))
    for key in sorted(set(found) - set(opened)):
        await notify.add(session, admins, "disk_health", {"state": "open", **found[key]}, LINK)
    for key in sorted(set(opened) - set(found)):
        await notify.add(session, admins, "disk_health", {"state": "resolved", **opened[key]}, LINK)
    state = {"open": found, "checked_at": now.isoformat(), "error": None, "error_code": None}
    await _write_state(session, state)
    return state


async def run_once(settings: Settings) -> bool:
    """One round if the plugin is on and configured, on one node of the cluster."""
    engine = get_engine(settings)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        state = await plugins.read(session, fresh=True)
        if not plugins.is_on(state, PLUGIN):
            return False
        t = proxmox.target(plugins.options_of(state, PLUGIN))
        if not t.ready:
            return False
    async with singleton.once(settings, "schijfbeheer-monitor") as mine:
        if not mine:
            return False
        async with AsyncSession(engine, expire_on_commit=False) as session:
            # Every node runs this loop: skip when another node checked this hour
            if not due(await read_state(session), datetime.now(UTC)):
                return False
            await check(session, t)
    return True


def due(state: dict[str, Any], now: datetime) -> bool:
    try:
        last = datetime.fromisoformat(str(state.get("checked_at")))
    except ValueError:
        return True
    return (now - last).total_seconds() >= ROUND_S * 0.9


async def loop(settings: Settings) -> None:
    """The task of the plugin."""
    await asyncio.sleep(START_S)
    while True:
        try:
            await run_once(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - try again next round
            log.exception("schijfbeheer: check failed")
        await asyncio.sleep(ROUND_S)
