"""Thuis → Voertuigen: de planning en de onderdelen (plugin thuis-voertuigen, docs/thuis.md).

    GET    /api/v1/thuis/voertuigplan/klussen              → {items} (van alle voertuigen)
    POST   /api/v1/thuis/voertuigplan/klussen              {title, data: {voertuig, …}} → klus
    PATCH  /api/v1/thuis/voertuigplan/klussen/{id}         {title?, data?} → klus
    DELETE /api/v1/thuis/voertuigplan/klussen/{id}         → 204
    POST   /api/v1/thuis/voertuigplan/klussen/{id}/klaar   {at?, km?, kost?} → log
    GET    /api/v1/thuis/voertuigplan/onderdelen           → {items}
    POST   /api/v1/thuis/voertuigplan/onderdelen           {title, data} → onderdeel
    PATCH  /api/v1/thuis/voertuigplan/onderdelen/{id}      {title?, data?} → onderdeel
    DELETE /api/v1/thuis/voertuigplan/onderdelen/{id}      → 204
    POST   /api/v1/thuis/voertuigplan/onderdelen/{id}/gebruik {aantal, log_id} → {part, log}

Een klus hoort bij een voertuig en volgt het recht daarop (delen.py). Een onderdeel kan bij een
voertuig horen, of los in voorraad liggen: dan ziet alleen de eigenaar het. Wie iets toevoegt aan
een gedeeld voertuig, voegt het toe bij de eigenaar.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db import Session
from app.models import HomeItem, HomeLog
from app.thuis import herinneringen as H
from app.thuis import kinds as K
from app.thuis import store
from app.thuis.crud import Cfg, Me, forbidden, invalid, not_found

STATES = ("gepland", "bezig", "testen")
PRIORITIES = ("laag", "normaal", "hoog")
# Op deze logs kun je onderdelen boeken
PART_LOGS = ("onderhoud", "herstelling", "upgrade")

router = APIRouter(prefix="/api/v1/thuis/voertuigplan", tags=["thuis"])


class PlanIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    data: dict[str, Any] = Field(default_factory=dict)


class PlanPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=300)
    data: dict[str, Any] | None = None


class FinishIn(BaseModel):
    at: str | None = Field(None, max_length=40)
    km: float | None = Field(None, ge=0, le=1e8)
    kost: float | None = Field(None, ge=0, le=1e9)


class UseIn(BaseModel):
    aantal: float = Field(gt=0, le=1e6)
    log_id: uuid.UUID


async def _vehicle(session, user, value: Any, need: str) -> tuple[HomeItem, str]:
    try:
        return await store.reach(session, user.id, uuid.UUID(str(value)), ("vehicle",), need)
    except (store.NotFound, ValueError):
        raise not_found() from None
    except K.Forbidden:
        raise forbidden() from None


async def _reach(
    session, user, item_id: uuid.UUID, kind: str, need: str
) -> tuple[HomeItem, HomeItem | None]:
    """Een klus of onderdeel, met zijn voertuig: van jezelf, of via het recht op dat voertuig."""
    i = await session.get(HomeItem, item_id)
    if i is None or i.kind != kind:
        raise not_found()
    v = await store.vehicle_of(session, i)
    if i.user_id != user.id:
        if v is None:
            raise not_found()
        await _vehicle(session, user, v.id, need)
    return i, v


async def _list(session, user, kind: str) -> list[dict[str, Any]]:
    """Eigen klussen of onderdelen, en die van voertuigen die met deze gebruiker gedeeld zijn."""
    vehicles = {
        str(v.id): v for v in await store.items(session, user.id, ("vehicle",), shared=True)
    }
    owners = {user.id, *(v.user_id for v in vehicles.values())}
    rows = await session.scalars(
        select(HomeItem)
        .where(HomeItem.user_id.in_(owners), HomeItem.kind == kind, HomeItem.archived.is_(False))
        .order_by(HomeItem.created_at)
    )
    out = []
    for i in rows.all():
        v = vehicles.get(str((i.data or {}).get("voertuig")))
        if v is not None and v.user_id != i.user_id:
            v = None
        if i.user_id != user.id and v is None:
            continue
        if kind == "vehicle_task" and (v is None or v.archived):
            continue
        out.append(_out(i, v))
    return out


def _out(i: HomeItem, v: HomeItem | None) -> dict[str, Any]:
    return {**store.item_out(i), "vehicle": v.title if v is not None else None}


def _check(kind: str, data: dict[str, Any]) -> None:
    n = {k: K.number(data.get(k)) for k in ("aantal", "minimum", "prijs", "kost", "km")}
    if any(v is not None and v < 0 for v in n.values()):
        raise K.Invalid("Een aantal of bedrag kan niet onder nul")
    if kind != "vehicle_task":
        return
    for key, allowed in (
        ("status", STATES),
        ("soort", store.TASK_LOGS),
        ("prioriteit", PRIORITIES),
    ):
        if data.get(key) and data[key] not in allowed:
            raise K.Invalid(f"{key}: onbekende keuze")


async def _add(session, user, settings, kind: str, body: PlanIn) -> dict[str, Any]:
    wanted = body.data.get("voertuig")
    if kind == "vehicle_task" and not wanted:
        raise invalid(K.Invalid("Kies een voertuig", "thuis_pick_vehicle"))
    v = (await _vehicle(session, user, wanted, "write"))[0] if wanted else None
    data = {**({"status": "gepland"} if kind == "vehicle_task" else {}), **body.data}
    try:
        _check(kind, data)
        i = await store.create(session, v.user_id if v else user.id, kind, body.title, data)
    except K.Invalid as e:
        raise invalid(e) from None
    await H.sync_agenda_soon(settings, i.user_id)
    return _out(i, v)


async def _change(
    session, user, settings, kind: str, item_id: uuid.UUID, body: PlanPatch
) -> dict[str, Any]:
    i, v = await _reach(session, user, item_id, kind, "write")
    data = dict(body.data or {})
    if "voertuig" in data and data["voertuig"] != (i.data or {}).get("voertuig"):
        if data["voertuig"]:
            v = (await _vehicle(session, user, data["voertuig"], "write"))[0]
            if v.user_id != i.user_id:
                raise invalid(K.Invalid("Dat voertuig is van iemand anders", "thuis_other_owner"))
        elif kind == "vehicle_task":
            raise invalid(K.Invalid("Kies een voertuig", "thuis_pick_vehicle"))
        elif i.user_id != user.id:
            # Los van het voertuig ziet alleen de eigenaar het nog
            raise forbidden()
        else:
            v = None
    try:
        _check(kind, data)
        await store.update(session, i, {"title": body.title, "data": data})
    except K.Invalid as e:
        raise invalid(e) from None
    await H.sync_agenda_soon(settings, i.user_id)
    return _out(i, v)


async def _remove(session, user, settings, kind: str, item_id: uuid.UUID) -> Response:
    i, _v = await _reach(session, user, item_id, kind, "write")
    owner = i.user_id
    await store.remove(session, i)
    await H.sync_agenda_soon(settings, owner)
    return Response(status_code=204)


# --- planning -------------------------------------------------------------------------------


@router.get("/klussen")
async def tasks(user: Me, session: Session) -> dict[str, Any]:
    return {"items": await _list(session, user, "vehicle_task")}


@router.post("/klussen", status_code=201)
async def add_task(body: PlanIn, user: Me, session: Session, settings: Cfg) -> dict[str, Any]:
    return await _add(session, user, settings, "vehicle_task", body)


@router.patch("/klussen/{item_id}")
async def change_task(
    item_id: uuid.UUID, body: PlanPatch, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    return await _change(session, user, settings, "vehicle_task", item_id, body)


@router.delete("/klussen/{item_id}", status_code=204)
async def remove_task(item_id: uuid.UUID, user: Me, session: Session, settings: Cfg) -> Response:
    return await _remove(session, user, settings, "vehicle_task", item_id)


@router.post("/klussen/{item_id}/klaar")
async def finish(
    item_id: uuid.UUID, body: FinishIn, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    i, v = await _reach(session, user, item_id, "vehicle_task", "write")
    if v is None or i.archived:
        raise not_found()
    x = await store.finish_task(session, i, body.at, body.km, body.kost)
    await H.sync_agenda_soon(settings, i.user_id)
    return store.log_out(x)


# --- onderdelen -----------------------------------------------------------------------------


@router.get("/onderdelen")
async def parts(user: Me, session: Session) -> dict[str, Any]:
    return {"items": await _list(session, user, "vehicle_part")}


@router.post("/onderdelen", status_code=201)
async def add_part(body: PlanIn, user: Me, session: Session, settings: Cfg) -> dict[str, Any]:
    return await _add(session, user, settings, "vehicle_part", body)


@router.patch("/onderdelen/{item_id}")
async def change_part(
    item_id: uuid.UUID, body: PlanPatch, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    return await _change(session, user, settings, "vehicle_part", item_id, body)


@router.delete("/onderdelen/{item_id}", status_code=204)
async def remove_part(item_id: uuid.UUID, user: Me, session: Session, settings: Cfg) -> Response:
    return await _remove(session, user, settings, "vehicle_part", item_id)


def _count(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else f"{n:g}"


@router.post("/onderdelen/{item_id}/gebruik")
async def use_part(item_id: uuid.UUID, body: UseIn, user: Me, session: Session) -> dict[str, Any]:
    """Uit de voorraad op een beurt boeken: het aantal gaat omlaag, de prijs komt bij de kost."""
    part, v = await _reach(session, user, item_id, "vehicle_part", "write")
    x = await session.get(HomeLog, body.log_id)
    if x is None or x.kind not in PART_LOGS:
        raise not_found()
    target, _level = await _vehicle(session, user, x.item_id, "write")
    if v is not None and v.id != target.id:
        raise invalid(
            K.Invalid("Dat onderdeel hoort bij een ander voertuig", "thuis_other_vehicle")
        )
    # De rij vast, zodat twee mensen niet hetzelfde stuk boeken (SQLite schrijft al een voor een)
    await session.refresh(part, with_for_update=True)
    stock = K.number((part.data or {}).get("aantal")) or 0
    if body.aantal > stock:
        raise invalid(K.Invalid("Zoveel stuks heb je niet meer", "thuis_no_stock"))
    left = round(stock - body.aantal, 3)
    part.data = {**part.data, "aantal": int(left) if left.is_integer() else left}
    part.updated_at = store.now()
    data = dict(x.data or {})
    line = f"{_count(body.aantal)}× {part.title}"
    data["onderdelen"] = ", ".join(p for p in (data.get("onderdelen"), line) if p)[: K.MAX_TEXT]
    price = K.number(part.data.get("prijs"))
    if price:
        data["kost"] = round((K.number(data.get("kost")) or 0) + price * body.aantal, 2)
        x.value = data["kost"]
    x.data = data
    await session.commit()
    return {"part": _out(part, v), "log": store.log_out(x)}
