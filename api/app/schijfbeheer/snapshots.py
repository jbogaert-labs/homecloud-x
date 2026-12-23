"""Periodic snapshots (plugin schijfbeheer, phase C; docs/disk-management.md), like the
periodic snapshot tasks of TrueNAS.

A schedule is one dataset on one node: every hour, day or week a snapshot named
`auto-<every>-<YYYYMMDD-HHMM>` (UTC), and of those (only those) the newest `keep` stay; older
ones are destroyed. Everything goes through ClusterForge (cf.py), so only with "Allow changes"
on and ClusterForge configured. The schedules live in the setting "schijfbeheer_snapshots"
(no migration). One node of the cluster runs a round (singleton).
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins, singleton
from app.config import Settings
from app.db import get_engine
from app.models import Setting
from app.schijfbeheer import cf
from app.schijfbeheer.proxmox import PveError

log = logging.getLogger("platform.schijfbeheer")

PLUGIN = "schijfbeheer"
STATE = "schijfbeheer_snapshots"
EVERY_S = {"hourly": 3600, "daily": 86400, "weekly": 7 * 86400}
MAX_SCHEDULES = 50
MAX_KEEP = 1000
ROUND_S = 300
START_S = 90
DATASET = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,62}(/[A-Za-z0-9_.:-]{1,60}){0,15}$")


def prefix(every: str) -> str:
    return f"auto-{every}-"


def snapshot_name(every: str, now: datetime) -> str:
    return prefix(every) + now.strftime("%Y%m%d-%H%M")


async def read(session: AsyncSession) -> list[dict[str, Any]]:
    row = await session.get(Setting, STATE, populate_existing=True)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    return [s for s in value.get("schedules") or [] if isinstance(s, dict)]


async def _write(session: AsyncSession, schedules: list[dict[str, Any]]) -> None:
    row = await session.get(Setting, STATE, populate_existing=True)
    value = {"schedules": schedules}
    if row is None:
        session.add(Setting(key=STATE, value=value))
    else:
        row.value = value
    await session.commit()


def validate(node: str, dataset: str, every: str, keep: int, recursive: bool) -> None:
    if not cf.NODE.fullmatch(node or ""):
        raise PveError("schijfbeheer_not_found", "Onbekende node, pool of schijf", 404)
    if not DATASET.fullmatch(dataset or ""):
        raise PveError("schijfbeheer_dataset", "Kies een dataset, bv. tank/media", 422)
    if every not in EVERY_S:
        raise PveError("schijfbeheer_every", "Kies elk uur, elke dag of elke week", 422)
    if not 1 <= keep <= MAX_KEEP:
        raise PveError("schijfbeheer_keep", "Bewaar tussen 1 en 1000 snapshots", 422)


async def add(
    session: AsyncSession, node: str, dataset: str, every: str, keep: int, recursive: bool
) -> dict[str, Any]:
    validate(node, dataset, every, keep, recursive)
    schedules = await read(session)
    if len(schedules) >= MAX_SCHEDULES:
        raise PveError("schijfbeheer_schedules_full", "Hoogstens 50 schema's", 422)
    if any(
        s["node"] == node and s["dataset"] == dataset and s["every"] == every for s in schedules
    ):
        raise PveError(
            "schijfbeheer_schedule_exists",
            "Deze dataset heeft al een schema met die frequentie",
            409,
        )
    s = {
        "id": secrets.token_hex(6),
        "node": node,
        "dataset": dataset,
        "every": every,
        "keep": keep,
        "recursive": recursive,
        "last_run": None,
        "last_error": None,
    }
    await _write(session, [*schedules, s])
    return s


async def remove(session: AsyncSession, schedule_id: str) -> dict[str, Any]:
    schedules = await read(session)
    gone = next((s for s in schedules if s.get("id") == schedule_id), None)
    if gone is None:
        raise PveError("schijfbeheer_not_found", "Onbekende node, pool of schijf", 404)
    await _write(session, [s for s in schedules if s.get("id") != schedule_id])
    return gone


def due(s: dict[str, Any], now: datetime) -> bool:
    try:
        last = datetime.fromisoformat(str(s.get("last_run")))
    except ValueError:
        return True
    # A little early is fine: the round runs every 5 minutes
    return (now - last).total_seconds() >= EVERY_S.get(str(s.get("every")), 86400) - ROUND_S / 2


def to_prune(snapshots: list[dict[str, Any]], dataset: str, every: str, keep: int) -> list[str]:
    """The automatic snapshots of this schedule beyond the newest `keep` (oldest first). Manual
    snapshots and those of another schedule never count."""
    mine = [
        s
        for s in snapshots
        if isinstance(s, dict) and str(s.get("name", "")).startswith(f"{dataset}@{prefix(every)}")
    ]
    mine.sort(key=lambda s: (int(s.get("created") or 0), str(s.get("name"))))
    return [str(s["name"]) for s in mine[: max(0, len(mine) - keep)]]


async def run_schedule(t: cf.CfTarget, s: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Make the snapshot, then prune. Returns the schedule with last_run/last_error."""
    out = {**s, "last_run": now.isoformat(), "last_error": None}
    try:
        await cf.action(
            t,
            s["node"],
            "snapshot_create",
            {
                "dataset": s["dataset"],
                "name": snapshot_name(s["every"], now),
                "recursive": bool(s.get("recursive")),
            },
            dry_run=False,
        )
        st = await cf.state(t, s["node"])
        for name in to_prune(st.get("snapshots") or [], s["dataset"], s["every"], int(s["keep"])):
            await cf.action(t, s["node"], "snapshot_destroy", {"snapshot": name}, dry_run=False)
    except PveError as e:
        out["last_error"] = e.message[:300]
        log.info("schijfbeheer: snapshot schedule %s failed (%s)", s.get("id"), e.code)
    return out


async def run_once(settings: Settings, now: datetime | None = None) -> int:
    """One round: every due schedule once. Returns how many ran."""
    engine = get_engine(settings)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        state = await plugins.read(session, fresh=True)
        if not plugins.is_on(state, PLUGIN):
            return 0
        options = plugins.options_of(state, PLUGIN)
        t = cf.target(options)
        if not t.ready or options.get("allow_writes") not in (True, 1, "1", "true", "on"):
            return 0
    ran = 0
    async with singleton.once(settings, "schijfbeheer-snapshots") as mine:
        if not mine:
            return 0
        async with AsyncSession(engine, expire_on_commit=False) as session:
            now = now or datetime.now(UTC)
            done: dict[str, dict[str, Any]] = {}
            for s in await read(session):
                if due(s, now):
                    done[s["id"]] = await run_schedule(t, s, now)
                    ran += 1
            if done:
                # Read again: an admin may have changed the list meanwhile
                fresh = await read(session)
                await _write(session, [done.get(s.get("id"), s) for s in fresh])
    return ran


async def loop(settings: Settings) -> None:
    """The task of the plugin."""
    await asyncio.sleep(START_S)
    while True:
        try:
            await run_once(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - try again next round
            log.exception("schijfbeheer: snapshot round failed")
        await asyncio.sleep(ROUND_S)
