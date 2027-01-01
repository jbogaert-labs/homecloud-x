"""Thuis → Winkelkaarten (plugin thuis-winkelkaarten, docs/winkelkaarten.md): klantenkaarten met
hun streepjescode of QR-code, om aan de kassa te tonen.

De gewone routes (toevoegen, wijzigen, weggooien, de map met de foto, delen): app/thuis/crud.py.
Daarbij:

    GET  /api/v1/thuis/winkelkaarten                    → {items: [kaart], lists: {lijst: kaart}}
    POST /api/v1/thuis/winkelkaarten/sync  {changes}    → {results, items, lists}
         wat een toestel zonder internet deed, in volgorde; daarna de hele lijst. Een nieuwe kaart
         krijgt haar id van het toestel, zodat nog eens sturen er geen tweede maakt.
    PUT  /api/v1/thuis/winkelkaarten/lijsten/{lijst} {card_id} → {lists}
         de kaart bij een boodschappenlijst, alleen voor jezelf: een id, "" (geen) of null
         (weer op naam)
    GET  /api/v1/thuis/winkelkaarten/export             → je eigen kaarten als JSON
    POST /api/v1/thuis/winkelkaarten/import {cards}     → {added, skipped, invalid}

Een kaart: {id, title, data: {nummer, codetype, kaartnummer?, kleur?, notities?, foto?}, favorite,
used_at, shared, ...}. favorite en used_at zijn van wie kijkt (app/thuis/kaarten.py)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import Session
from app.models import HomeItem, HomeShare, User
from app.thuis import crud, delen, kaarten, store
from app.thuis import kinds as K
from app.thuis.crud import Me, not_found

PREFIX = "/api/v1/thuis/winkelkaarten"
KIND = ("card",)
FORMAT = "homecloud-x.winkelkaarten"

router = APIRouter(prefix=PREFIX, tags=["thuis"])


class Change(BaseModel):
    id: uuid.UUID
    op: Literal["new", "edit", "delete", "favorite", "used"]
    title: str | None = Field(None, min_length=1, max_length=300)
    data: dict[str, Any] | None = None
    on: bool = True
    at: datetime | None = None


class SyncIn(BaseModel):
    changes: list[Change] = Field(default_factory=list, max_length=500)


class ListCard(BaseModel):
    card_id: uuid.UUID | Literal[""] | None = None


class CardIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    data: dict[str, Any]
    favorite: bool = False


class ImportIn(BaseModel):
    format: Literal["homecloud-x.winkelkaarten"]
    cards: list[CardIn] = Field(max_length=2000)


async def _levels(
    session: AsyncSession, user_id: uuid.UUID, rows: list[HomeItem]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Van wie de kaarten van anderen zijn en of wijzigen mag, in één keer voor de hele lijst."""
    others = [i for i in rows if i.user_id != user_id]
    if not others:
        return {}
    write = set(
        (
            await session.scalars(
                select(HomeShare.item_id).where(
                    HomeShare.item_id.in_([i.id for i in others]),
                    HomeShare.permission == "write",
                    delen.for_user(user_id),
                )
            )
        ).all()
    )
    names = {
        uid: name
        for uid, name in (
            await session.execute(
                select(User.id, User.display_name).where(User.id.in_({i.user_id for i in others}))
            )
        ).all()
    }
    return {i.id: {"owner": names.get(i.user_id, ""), "write": i.id in write} for i in others}


async def overview(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    rows = await store.items(session, user_id, KIND, archived=False, shared=True)
    state = await kaarten.own_state(session, user_id)
    levels = await _levels(session, user_id, rows)
    fav = set(state["fav"])
    items = [
        {
            **store.item_out(i),
            "shared": levels.get(i.id),
            "favorite": str(i.id) in fav,
            "used_at": state["used"].get(str(i.id)),
        }
        for i in rows
    ]
    seen = {x["id"] for x in items}
    lists = {k: v for k, v in state["lists"].items() if not v or v in seen}
    return {"items": items, "lists": lists}


@router.get("")
async def cards(user: Me, session: Session) -> dict[str, Any]:
    return await overview(session, user.id)


async def _apply(session: AsyncSession, user: User, c: Change, state: dict[str, Any]) -> None:
    """Eén wijziging van een toestel; store.NotFound, K.Forbidden of K.Invalid als het niet kan."""
    if c.op == "new":
        there = await session.get(HomeItem, c.id)
        if there is None:
            if c.title is None:
                raise K.Invalid("Geef de kaart een naam")
            await store.create(
                session, user.id, "card", c.title, c.data or {}, item_id=c.id, commit=False
            )
            return
        # Het antwoord op de vorige poging kwam niet aan: dezelfde kaart, geen tweede
        i = await store.own(session, user.id, c.id, KIND)
        await store.update(session, i, {"title": c.title, "data": c.data}, commit=False)
        return
    if c.op == "delete":
        try:
            i = await store.own(session, user.id, c.id, KIND)
        except store.NotFound:
            if await session.get(HomeItem, c.id) is None:
                return  # al weg: dat was de bedoeling
            raise
        await store.remove(session, i)
        return
    need = "write" if c.op == "edit" else "read"
    i, _level = await store.reach(session, user.id, c.id, KIND, need)
    if c.op == "edit":
        # Alleen de velden die het toestel wijzigde: wat een ander intussen deed, blijft
        await store.update(session, i, {"title": c.title, "data": c.data}, commit=False)
    elif c.op == "favorite":
        kaarten.set_favorite(state, str(i.id), c.on)
    else:
        kaarten.set_used(state, str(i.id), c.at)


@router.post("/sync")
async def sync(body: SyncIn, user: Me, session: Session) -> dict[str, Any]:
    user_id = user.id
    results: list[dict[str, Any]] = []
    state = await kaarten.own_state(session, user_id)
    for c in body.changes:
        code = None
        try:
            await _apply(session, user, c, state)
        except store.NotFound:
            code = "not_found"
        except K.Forbidden:
            code = "thuis_read_only"
        except K.Invalid as e:
            code = e.code
        results.append({"id": str(c.id), "op": c.op, "ok": code is None, "code": code})
    if body.changes:
        rows = await store.items(session, user_id, KIND, shared=True)
        kaarten.prune(state, {str(i.id) for i in rows})
        await kaarten.put_state(session, user_id, state)
        await session.commit()
    return {"results": results, **await overview(session, user_id)}


@router.put("/lijsten/{list_id}")
async def list_card(
    list_id: uuid.UUID, body: ListCard, user: Me, session: Session
) -> dict[str, Any]:
    card = body.card_id
    if isinstance(card, uuid.UUID):
        try:
            await store.reach(session, user.id, card, KIND)
        except store.NotFound:
            raise not_found() from None
    state = await kaarten.own_state(session, user.id)
    kaarten.set_list(state, str(list_id), None if card is None else str(card))
    await kaarten.put_state(session, user.id, state)
    await session.commit()
    return {"lists": state["lists"]}


@router.get("/export")
async def export(user: Me, session: Session, response: Response) -> dict[str, Any]:
    """Je eigen kaarten. Geen CSV: een rekenblad maakt van een kaartnummer een getal en laat de
    nullen vooraan weg. Foto's staan in Bestanden en gaan niet mee."""
    rows = await store.items(session, user.id, KIND)
    fav = set((await kaarten.own_state(session, user.id))["fav"])
    response.headers["Content-Disposition"] = 'attachment; filename="winkelkaarten.json"'
    return {
        "format": FORMAT,
        "version": 1,
        "cards": [
            {
                "title": i.title,
                "data": {k: v for k, v in (i.data or {}).items() if k != "foto"},
                "favorite": str(i.id) in fav,
            }
            for i in rows
        ],
    }


@router.post("/import")
async def import_cards(body: ImportIn, user: Me, session: Session) -> dict[str, int]:
    """Een export teruglezen; een kaart die je al hebt (zelfde type en nummer) slaat hij over."""

    def same(data: dict[str, Any]) -> tuple[str, str]:
        return str(data.get("codetype")), str(data.get("nummer"))

    have = {same(i.data or {}) for i in await store.items(session, user.id, KIND)}
    state = await kaarten.own_state(session, user.id)
    out = {"added": 0, "skipped": 0, "invalid": 0}
    for card in body.cards:
        data = {k: v for k, v in card.data.items() if k != "foto"}
        try:
            clean = kaarten.check(K.coerce("card", data))
            if same(clean) in have:
                out["skipped"] += 1
                continue
            i = await store.create(session, user.id, "card", card.title, data, commit=False)
        except K.Invalid:
            out["invalid"] += 1
            continue
        have.add(same(clean))
        out["added"] += 1
        if card.favorite:
            kaarten.set_favorite(state, str(i.id), True)
    await kaarten.put_state(session, user.id, state)
    await session.commit()
    return out


crud.build(PREFIX, KIND, router=router, shared=True)
