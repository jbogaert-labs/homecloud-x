"""Thuis: het overzicht en de herinneringen (plugin thuis, docs/thuis.md).

    GET    /api/v1/thuis                         → {plugins, counts, reminders, costs}
    GET    /api/v1/thuis/herinneringen?alles=1   → {items} (standaard: actief)
    POST   /api/v1/thuis/herinneringen           {title, due, every?, unit?, lead_days?, notes?,
                                                  item_id?} → herinnering
    PATCH  /api/v1/thuis/herinneringen/{id}      → herinnering
    DELETE /api/v1/thuis/herinneringen/{id}      → 204
    POST   /api/v1/thuis/herinneringen/{id}/gedaan    {on?} → herinnering
    POST   /api/v1/thuis/herinneringen/{id}/uitstellen {days} → herinnering
    POST   /api/v1/thuis/agenda                  → 204 (de agenda "Thuis" nu bijwerken)

Een herinnering van een ding hoort bij de plugin van dat ding; een vaste (met key) beheert de
plugin zelf: die kun je wel afvinken of uitstellen, maar niet wijzigen of weghalen.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import plugins, vertaal
from app.bounds import Day
from app.db import Session
from app.models import HomeItem, HomeReminder
from app.thuis import delen, store
from app.thuis import herinneringen as H
from app.thuis import kinds as K
from app.thuis.crud import Cfg, Me, forbidden, invalid, not_found

router = APIRouter(prefix="/api/v1/thuis", tags=["thuis"], dependencies=[Depends(vertaal.taal)])

Unit = Literal["day", "week", "month", "year"]


class ReminderIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    due: Day
    every: int | None = Field(None, ge=1, le=1000)
    unit: Unit = "day"
    lead_days: int = Field(0, ge=0, le=365)
    notes: str = Field("", max_length=5000)
    item_id: uuid.UUID | None = None


class ReminderPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=300)
    due: Day | None = None
    every: int | None = Field(None, ge=0, le=1000)
    unit: Unit | None = None
    lead_days: int | None = Field(None, ge=0, le=365)
    notes: str | None = Field(None, max_length=5000)
    active: bool | None = None


class DoneIn(BaseModel):
    on: Day | None = None


class SnoozeIn(BaseModel):
    days: int = Field(ge=1, le=365)


def on_plugins() -> list[str]:
    state = plugins.current()
    return [p for p in ("thuis", *K.PLUGIN_KINDS) if plugins.is_on(state, p)]


@router.get("")
async def overview(user: Me, session: Session) -> dict[str, Any]:
    on = on_plugins()
    kinds = tuple(k for p in on for k in K.PLUGIN_KINDS.get(p, ()))
    counts: dict[str, int] = {}
    if kinds:
        rows = await session.execute(
            select(HomeItem.kind, func.count())
            .where(delen.visible(user.id), HomeItem.kind.in_(kinds), HomeItem.archived.is_(False))
            .group_by(HomeItem.kind)
        )
        counts = {k: int(n) for k, n in rows.all()}
    day = store.today()
    rems = [
        r
        for r in await store.reminders(session, user.id, on, shared=True)
        if r.active and r.due <= day + timedelta(days=60)
    ]
    costs = None
    if "thuis-kosten" in on:
        rows = await store.items(session, user.id, ("cost",), archived=False)
        month = 0.0
        for i in rows:
            d = i.data or {}
            if d.get("actief", True) is False:
                continue
            month += float(d.get("bedrag") or 0) * K.PER_MONTH.get(
                str(d.get("periode") or "maand"), 1.0
            )
        costs = {"month": round(month, 2), "year": round(month * 12, 2), "count": len(rows)}
    return {
        "plugins": on,
        "counts": counts,
        "reminders": [store.reminder_out(r, day) for r in rems],
        "costs": costs,
    }


@router.get("/herinneringen")
async def list_reminders(user: Me, session: Session, alles: bool = False) -> dict[str, Any]:
    rows = await store.reminders(session, user.id, on_plugins(), shared=True)
    day = store.today()
    return {"items": [store.reminder_out(r, day) for r in rows if alles or r.active]}


async def _own(session, user, reminder_id: uuid.UUID) -> HomeReminder:
    """Een eigen herinnering, of die van een ding dat je mee mag bijhouden."""
    r = await session.get(HomeReminder, reminder_id)
    if r is None:
        raise not_found()
    if r.user_id != user.id:
        await _writable(session, user, r.item_id)
    return r


async def _writable(session, user, item_id: uuid.UUID | None) -> HomeItem:
    i = await session.get(HomeItem, item_id) if item_id else None
    if i is None:
        raise not_found()
    # Een geplande klus volgt het recht op zijn voertuig
    on = await store.vehicle_of(session, i) if i.kind == "vehicle_task" else i
    level = await delen.level(session, user.id, on or i)
    if level is None:
        raise not_found()
    if level == "read":
        raise forbidden()
    return i


@router.post("/herinneringen", status_code=201)
async def add_reminder(
    body: ReminderIn, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    plugin, owner = "thuis", user.id
    if body.item_id is not None:
        i = await _writable(session, user, body.item_id)
        owner = i.user_id
        plugin = K.KINDS[i.kind].plugin
    count = await session.scalar(
        select(func.count()).select_from(HomeReminder).where(HomeReminder.user_id == owner)
    )
    if (count or 0) >= 5000:
        raise invalid(K.Invalid("Te veel herinneringen"))
    r = HomeReminder(
        user_id=owner,
        item_id=body.item_id,
        plugin=plugin,
        title=body.title.strip(),
        due=body.due,
        every=body.every,
        unit=body.unit,
        lead_days=body.lead_days,
        notes=body.notes,
        created_at=store.now(),
    )
    session.add(r)
    await session.commit()
    await H.sync_agenda_soon(settings, owner)
    return store.reminder_out(r)


@router.patch("/herinneringen/{reminder_id}")
async def change_reminder(
    reminder_id: uuid.UUID, body: ReminderPatch, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    r = await _own(session, user, reminder_id)
    owner = r.user_id
    changes = body.model_dump(exclude_unset=True)
    if r.key and set(changes) - {"active", "notes", "lead_days"}:
        raise invalid(K.Invalid("Deze herinnering volgt het ding zelf; wijzig het ding"))
    for k, v in changes.items():
        if k == "every":
            v = v or None
        if v is not None or k == "every":
            setattr(r, k, v)
    if "due" in changes:
        r.notified_for = None
    await session.commit()
    await H.sync_agenda_soon(settings, owner)
    return store.reminder_out(r)


@router.delete("/herinneringen/{reminder_id}", status_code=204)
async def remove_reminder(
    reminder_id: uuid.UUID, user: Me, session: Session, settings: Cfg
) -> Response:
    r = await _own(session, user, reminder_id)
    owner = r.user_id
    if r.key:
        raise invalid(K.Invalid("Deze herinnering volgt het ding zelf; wijzig het ding"))
    await session.delete(r)
    await session.commit()
    await H.sync_agenda_soon(settings, owner)
    return Response(status_code=204)


@router.post("/herinneringen/{reminder_id}/gedaan")
async def done(
    reminder_id: uuid.UUID, body: DoneIn, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    r = await _own(session, user, reminder_id)
    owner = r.user_id
    after = await store.done(session, r, body.on)
    await H.sync_agenda_soon(settings, owner)
    if after is None:
        return {"id": str(reminder_id), "gone": True}
    return store.reminder_out(after)


@router.post("/herinneringen/{reminder_id}/uitstellen")
async def snooze(
    reminder_id: uuid.UUID, body: SnoozeIn, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    r = await _own(session, user, reminder_id)
    owner = r.user_id
    r.due = max(r.due, store.today()) + timedelta(days=body.days)
    r.notified_for = None
    await session.commit()
    await H.sync_agenda_soon(settings, owner)
    return store.reminder_out(r)


@router.post("/agenda", status_code=204)
async def agenda(user: Me, session: Session, settings: Cfg) -> Response:
    await H.sync_agenda(session, settings, user.id)
    return Response(status_code=204)
