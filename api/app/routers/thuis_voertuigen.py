"""Thuis → Voertuigen (plugin thuis-voertuigen, docs/thuis.md): de LubeLogger-vervanger.

Een voertuig met tanken, laden, onderhoud, herstellingen, upgrades, andere kosten (belasting,
verzekering) en kilometerstanden; vaste herinneringen voor keuring, verzekering en onderhoud
(om de zoveel maanden of kilometer, app/thuis/voertuig.py). De gewone routes en het delen:
app/thuis/crud.py; de planning en de onderdelen: thuis_voertuigplan.py. Daarbij:

    GET  /api/v1/thuis/voertuigen/{id}/statistiek   → verbruik, kosten per jaar en per km
    GET  /api/v1/thuis/voertuigen/{id}/log.csv      → de hele log als CSV
    POST /api/v1/thuis/voertuigen/import/lubelogger {url, username?, password?, api_key?}
                                                     → {vehicles, logs, reminders, tasks,
                                                     parts, files, skipped}
                                                     (alleen beheerders: de server haalt op)
    POST /api/v1/thuis/voertuigen/{id}/import/csv   {text, kind?, order?} → {logs, skipped, kind}
"""

from __future__ import annotations

import csv
import io
import uuid
from collections import defaultdict
from typing import Any, Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from app.db import Session
from app.errors import fail
from app.models import HomeItem, HomeLog
from app.thuis import crud, importeren, store, voertuig
from app.thuis.crud import Cfg, Me

PREFIX = "/api/v1/thuis/voertuigen"
COSTS = ("onderhoud", "herstelling", "upgrade", "kost")


def _f(x: Any) -> float | None:
    try:
        return float(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _energy(i: HomeItem, x: HomeLog) -> str | None:
    """ "fuel" (liters), "kwh" (laden) of None. Wat LubeLogger als tanken van een elektrisch
    voertuig kende, zijn kWh."""
    if x.kind == "laad":
        return "kwh"
    if x.kind == "tank":
        return "kwh" if (i.data or {}).get("brandstof") == "elektrisch" else "fuel"
    return None


def _amount(x: HomeLog) -> float:
    return _f((x.data or {}).get("kwh" if x.kind == "laad" else "liters")) or 0.0


def consumption(rows: list[HomeLog]) -> list[float]:
    """Verbruik per 100 km tussen telkens twee volle tanks (of twee keer laden tot hetzelfde
    peil)."""
    rows = sorted(
        (x for x in rows if _f((x.data or {}).get("km")) is not None),
        key=lambda x: (_f(x.data["km"]), store.aware(x.at)),
    )
    usage: list[float] = []
    last_full: float | None = None
    amount = 0.0
    for x in rows:
        d = x.data or {}
        full = d.get("peil" if x.kind == "laad" else "vol", True)
        if d.get("gemist"):
            last_full, amount = None, 0.0
            if full:
                last_full = _f(d["km"])
            continue
        amount += _amount(x)
        if full is False:
            continue
        km = _f(d["km"])
        if last_full is not None and km is not None and km > last_full and amount > 0:
            usage.append(round(amount / (km - last_full) * 100, 2))
        last_full, amount = km, 0.0
    return usage


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def summary(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    """Kilometerstand, verbruik (l/100 km en kWh/100 km), kosten en het volgende onderhoud."""
    data = i.data or {}
    kms = [_f((x.data or {}).get("km")) for x in logs]
    kms = [k for k in kms if k is not None]
    start = _f(data.get("km_start"))
    km_now = max(kms + ([start] if start is not None else []), default=None)
    fuel_rows = [x for x in logs if _energy(i, x) == "fuel"]
    kwh_rows = [x for x in logs if _energy(i, x) == "kwh"]
    usage, kwh_usage = consumption(fuel_rows), consumption(kwh_rows)
    fuel = sum(_f((x.data or {}).get("prijs")) or 0 for x in fuel_rows)
    fuel_l = sum(_amount(x) for x in fuel_rows)
    energy = sum(_f((x.data or {}).get("prijs")) or 0 for x in kwh_rows)
    kwh = sum(_amount(x) for x in kwh_rows)
    other = sum(_f((x.data or {}).get("kost")) or 0 for x in logs if x.kind in COSTS)
    total = fuel + energy + other
    distance = (
        (km_now - (min(kms + ([start] if start is not None else []), default=km_now) or 0))
        if km_now
        else 0
    )
    service = voertuig.next_service(i, logs)
    return {
        "km": km_now,
        "usage_avg": _avg(usage),
        "usage_last": usage[-1] if usage else None,
        "kwh_avg": _avg(kwh_usage),
        "kwh_last": kwh_usage[-1] if kwh_usage else None,
        "fuel_cost": round(fuel, 2),
        "fuel_liters": round(fuel_l, 2),
        "energy_cost": round(energy, 2),
        "energy_kwh": round(kwh, 2),
        "other_cost": round(other, 2),
        "total_cost": round(total, 2),
        "per_km": round(total / distance, 3) if distance and distance > 0 else None,
        "price_per_liter": round(fuel / fuel_l, 3) if fuel_l else None,
        "price_per_kwh": round(energy / kwh, 3) if kwh else None,
        "service_km": service,
        "service_left": round(service - km_now) if service and km_now is not None else None,
    }


def statistics(i: HomeItem, logs: list[HomeLog]) -> dict[str, Any]:
    years: dict[int, dict[str, float]] = defaultdict(
        lambda: {"fuel": 0.0, "energy": 0.0, "other": 0.0, "liters": 0.0, "kwh": 0.0}
    )
    points = []
    for x in logs:
        d = x.data or {}
        y = store.aware(x.at).year
        what = _energy(i, x)
        if what == "kwh":
            years[y]["energy"] += _f(d.get("prijs")) or 0
            years[y]["kwh"] += _amount(x)
        elif what == "fuel":
            years[y]["fuel"] += _f(d.get("prijs")) or 0
            years[y]["liters"] += _f(d.get("liters")) or 0
            if _f(d.get("prijs")) and _f(d.get("liters")):
                points.append(
                    {
                        "at": store.aware(x.at).date().isoformat(),
                        "price": round(_f(d["prijs"]) / _f(d["liters"]), 3),
                    }
                )
        elif x.kind in COSTS:
            years[y]["other"] += _f(d.get("kost")) or 0
    out = summary(i, logs)
    out["years"] = [
        {"year": y, **{k: round(v, 2) for k, v in years[y].items()}} for y in sorted(years)
    ]
    out["fuel_prices"] = sorted(points, key=lambda p: p["at"])[-200:]
    return out


router = APIRouter(prefix=PREFIX, tags=["thuis"])


class LubeIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    username: str = Field("", max_length=200)
    password: str = Field("", max_length=500)
    api_key: str = Field("", max_length=500)


class CsvIn(BaseModel):
    text: str = Field(min_length=1, max_length=importeren.MAX_CSV)
    kind: Literal["auto", "tank", "onderhoud", "herstelling", "upgrade", "kost", "km", "laad"] = (
        "auto"
    )
    order: Literal["", "dmy", "mdy"] = ""


@router.post("/import/lubelogger")
async def import_lubelogger(
    body: LubeIn, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    if user.role != "admin":
        raise fail(
            403,
            "admin_only",
            "Alleen een beheerder kan rechtstreeks uit LubeLogger overnemen; gebruik de CSV-export",
        )
    try:
        return await importeren.lubelogger(
            session, settings, user, body.url, body.username, body.password, body.api_key
        )
    except importeren.ImportError_ as e:
        raise fail(422, "thuis_import", str(e)) from None
    except Exception as e:  # noqa: BLE001 - netwerkfout, onverwacht antwoord
        raise fail(502, "thuis_import", f"Overnemen mislukt: {type(e).__name__}") from None


@router.get("/{item_id}/statistiek")
async def stats(item_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    try:
        i, _level = await store.reach(session, user.id, item_id, ("vehicle",))
    except store.NotFound:
        raise crud.not_found() from None
    return statistics(i, await store.logs(session, i.id))


CSV_FIELDS = (
    "km",
    "omschrijving",
    "kost",
    "prijs",
    "liters",
    "kwh",
    "vol",
    "peil",
    "station",
    "garage",
    "onderdelen",
    "notities",
)


def _cell(value: Any) -> Any:
    """Een cel van de CSV; tekst die een rekenblad als formule zou uitvoeren, blijft tekst."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "ja" if value else "nee"
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


@router.get("/{item_id}/log.csv")
async def export_log(item_id: uuid.UUID, user: Me, session: Session) -> Response:
    try:
        i, _level = await store.reach(session, user.id, item_id, ("vehicle",))
    except store.NotFound:
        raise crud.not_found() from None
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(("datum", "soort", *CSV_FIELDS))
    for x in await store.logs(session, i.id, store.MAX_LOGS):
        d = x.data or {}
        w.writerow(
            (store.aware(x.at).date().isoformat(), x.kind, *(_cell(d.get(k)) for k in CSV_FIELDS))
        )
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="voertuig.csv"'},
    )


@router.post("/{item_id}/import/csv")
async def import_csv(item_id: uuid.UUID, body: CsvIn, user: Me, session: Session) -> dict[str, Any]:
    try:
        i = await store.own(session, user.id, item_id, ("vehicle",))
    except store.NotFound:
        raise crud.not_found() from None
    try:
        return await importeren.lubelogger_csv(session, user, i, body.text, body.kind, body.order)
    except importeren.ImportError_ as e:
        raise fail(422, "thuis_import", str(e)) from None


router = crud.build(PREFIX, ("vehicle",), summary, router=router, shared=True)
