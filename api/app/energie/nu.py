"""The picture of now (docs/energie.md): solar, use in the house, and what comes from or goes to
the grid.

A number is only part of the picture while it is current: Home Assistant answered just now, the
sensor has a value, and that value is at most `max_leeftijd_s` old. In every other case the
number is left out (None) and the reading says why (`state`), so that an old value is never shown
as the present one. The last value and its time stay in the reading, for a line such as "no fresh
value since 12:03".

How old a value is, is counted from `reported` of the reading (app/energie/ha.py): in practice
the last time the value changed. A value that simply stays the same (0 kW injection at night, the
peak of the month) would then be called old. Two rules, both a choice of the admin, cover that:

- `zelfde_meter` (on by default): import, injection and the peaks come from one meter. While at
  least one of those sensors still changes, the meter is alive and the values of the others
  count as current (`via: "meter"`).
- `zon_stil_is_nul` (off by default): an inverter without sun reports nothing or stays at 0 W.
  That then counts as 0 W, marked as assumed (`zon_aangenomen`). A value other than 0 is never
  assumed.
"""

from __future__ import annotations

import asyncio
import time
import weakref
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.energie import ha, instellingen

# A page that stays open asks every few seconds; several viewers share one reading
CACHE_S = 5.0
_cache: tuple[float, dict[str, Any]] | None = None
_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


def forget() -> None:
    global _cache
    _cache = None


def _lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _locks.get(loop)
    if lock is None:
        lock = _locks[loop] = asyncio.Lock()
    return lock


def judge(r: ha.Reading | None, kind: str, at: datetime, max_age: int) -> dict[str, Any]:
    """One reading for the API: `state` is "ok", or why its value does not count: "ontbreekt"
    (Home Assistant does not know the sensor), "geen_waarde" (unavailable or not a number),
    "eenheid" (the unit does not fit this part) or "oud" (the value is older than max_age).
    `value` is in W or kWh."""
    if r is None or not r.found:
        return {"entity_id": r.entity_id if r else "", "state": "ontbreekt", "value": None}
    factor = (ha.POWER if kind == "vermogen" else ha.ENERGY).get(r.unit)
    age = max(0, int((at - r.reported).total_seconds())) if r.reported else None
    out: dict[str, Any] = {
        "entity_id": r.entity_id,
        "name": r.name,
        "unit": r.unit,
        "raw": r.raw,
        "value": round(r.value * factor, 3) if r.value is not None and factor else None,
        "at": r.reported.isoformat() if r.reported else None,
        "age_s": age,
    }
    if r.value is None:
        out["state"] = "geen_waarde"
    elif not factor:
        out["state"] = "eenheid"
    elif age is None or age > max_age:
        out["state"] = "oud"
    else:
        out["state"] = "ok"
    return out


def same_meter(readings: dict[str, dict[str, Any]], cfg: dict[str, Any]) -> None:
    """With `zelfde_meter`: while one sensor of the meter has a fresh value, the values of its
    other sensors that only stayed the same count as current too."""
    if not cfg["zelfde_meter"]:
        return
    meter = [readings[role] for role in instellingen.METER if role in readings]
    if any(r["state"] == "ok" for r in meter):
        for r in meter:
            if r["state"] == "oud":
                r["state"], r["via"] = "ok", "meter"


def flows(readings: dict[str, dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    """Solar, grid and house in W from the judged readings; None for what is not known now."""

    def now(role: str) -> float | None:
        r = readings.get(role)
        return float(r["value"]) if r and r["state"] == "ok" else None

    chosen = cfg["sensoren"]
    out: dict[str, Any] = {"zon_w": None, "afname_w": None, "injectie_w": None, "huis_w": None}
    grid = now("afname_vermogen")
    feed = now("injectie_vermogen")
    if "injectie_vermogen" in chosen:
        out["afname_w"] = max(grid, 0.0) if grid is not None else None
        out["injectie_w"] = max(feed, 0.0) if feed is not None else None
    elif grid is not None:
        # One sensor for the net flow: below zero is injection
        out["afname_w"], out["injectie_w"] = max(grid, 0.0), max(-grid, 0.0)
    sun = now("zon_vermogen")
    if "zon_vermogen" in chosen:
        r = readings["zon_vermogen"]
        silent = r["state"] == "geen_waarde" or (r["state"] == "oud" and r["value"] == 0)
        if sun is not None:
            out["zon_w"] = max(sun, 0.0)
        elif silent and cfg["zon_stil_is_nul"]:
            out["zon_w"], out["zon_aangenomen"] = 0.0, True
    if "afname_vermogen" in chosen and None not in (out["afname_w"], out["injectie_w"]):
        solar = out["zon_w"] if "zon_vermogen" in chosen else 0.0
        if solar is not None:
            # The sensors are not read at the same instant: never below zero
            out["huis_w"] = max(solar + out["afname_w"] - out["injectie_w"], 0.0)
    return {k: round(v, 1) if isinstance(v, float) else v for k, v in out.items()}


async def _fresh(cfg: dict[str, Any]) -> dict[str, Any]:
    chosen = cfg["sensoren"]
    base: dict[str, Any] = {
        "at": datetime.now(UTC).isoformat(),
        "max_leeftijd_s": cfg["max_leeftijd_s"],
        "readings": {},
        "zon_w": None,
        "afname_w": None,
        "injectie_w": None,
        "huis_w": None,
    }
    if not ha.configured():
        return {**base, "status": "niet_ingesteld"}
    if not any(role in chosen for role in instellingen.NOW):
        return {**base, "status": "geen_sensoren"}
    try:
        got, at = await ha.read(list(chosen.values()))
    except ha.HaError as e:
        return {**base, "status": "onbereikbaar", "code": e.code, "message": str(e)}
    readings = {
        role: judge(got.get(entity_id), instellingen.ROLES[role], at, cfg["max_leeftijd_s"])
        for role, entity_id in chosen.items()
    }
    same_meter(readings, cfg)
    out = {**base, "at": at.isoformat(), "readings": readings, **flows(readings, cfg)}
    known = {
        "afname_vermogen": "afname_w",
        "injectie_vermogen": "injectie_w",
        "zon_vermogen": "zon_w",
    }
    whole = all(out[key] is not None for role, key in known.items() if role in chosen)
    out["status"] = "ok" if whole else "onvolledig"
    return out


async def snapshot(session: AsyncSession, *, fresh: bool = False) -> dict[str, Any]:
    """The picture of now, read from Home Assistant at most every CACHE_S per process."""
    global _cache
    hit = _cache
    if not fresh and hit and time.monotonic() - hit[0] < CACHE_S:
        return hit[1]
    async with _lock():
        hit = _cache
        if not fresh and hit and time.monotonic() - hit[0] < CACHE_S:
            return hit[1]
        value = await _fresh(await instellingen.read(session))
        _cache = (time.monotonic(), value)
        return value
