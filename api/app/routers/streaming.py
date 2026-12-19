"""Streaming (plugin streaming, docs/streaming.md). Niet voor gasten.

GET    /api/v1/streaming                     → {services, pins}: de diensten die de beheerder
       toont (met webadres, Android-pakketten en uitleg) en de eigen spelers van de gebruiker
GET    /api/v1/streaming/embed/{id}?page=<origin> → {url, embed}: mag de dienst ingebed op de
       pagina met die origin (alleen diensten met mode probe; de server kijkt de headers na)
POST   /api/v1/streaming/pins {link, title}  → 201 Pin | 422 streaming_link / streaming_short_link
       | 409 streaming_too_many
DELETE /api/v1/streaming/pins/{id}           → 204 | 404 streaming_pin_not_found
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from app import errors, plugins
from app.db import Session
from app.security import CurrentUser
from app.streaming import diensten, inbedden, links, spelers

router = APIRouter(prefix="/api/v1/streaming", tags=["streaming"])


class ServiceOut(BaseModel):
    id: str
    name: str
    kind: str
    web: str
    # frame: altijd ingebed; probe: vraag /embed/{id}; window: eigen venster (of de eigen app)
    mode: str
    android: str
    android_tv: str
    embeds_links: bool
    note: str
    note_en: str
    custom: bool


class Overview(BaseModel):
    services: list[ServiceOut]
    pins: list[spelers.Pin]


class EmbedOut(BaseModel):
    url: str
    embed: bool


class PinIn(BaseModel):
    link: str = Field(min_length=1, max_length=links.MAX_LINK)
    title: str = Field(default="", max_length=200)


def _no_guests(user) -> None:
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")


def _out(d: diensten.Dienst) -> ServiceOut:
    return ServiceOut(
        id=d.id,
        name=d.name,
        kind=d.kind,
        web=d.web,
        mode=d.mode,
        android=d.android,
        android_tv=d.android_tv,
        embeds_links=d.embeds_links,
        note=d.note,
        note_en=d.note_en,
        custom=d.id.startswith("eigen-"),
    )


@router.get("", response_model=Overview)
async def overview(user: CurrentUser, session: Session):
    _no_guests(user)
    state = await plugins.read(session)
    return Overview(
        services=[_out(d) for d in diensten.shown(state)],
        pins=await spelers.load(session, user.id),
    )


@router.get("/embed/{service_id}", response_model=EmbedOut)
async def embed(
    service_id: str, user: CurrentUser, session: Session, page: str = Query(max_length=300)
):
    _no_guests(user)
    shown = diensten.shown(await plugins.read(session))
    found = next((d for d in shown if d.id == service_id), None)
    if found is None:
        raise errors.fail(404, "streaming_service_not_found", "Deze dienst staat niet aan")
    origin = plugins.origin_of(page)
    if found.mode != "probe" or not origin:
        return EmbedOut(url=found.web, embed=found.mode == "frame")
    site = plugins.origin_of(found.web)
    # Een http-adres in een https-pagina toont de browser nooit ingebed (gemengde inhoud)
    if origin.startswith("https://") and site.startswith("http://"):
        return EmbedOut(url=found.web, embed=False)
    return EmbedOut(url=found.web, embed=await inbedden.embeddable(found.web, origin, site))


@router.post("/pins", response_model=spelers.Pin, status_code=201)
async def add_pin(body: PinIn, user: CurrentUser, session: Session):
    _no_guests(user)
    if links.is_short(body.link):
        raise errors.fail(
            422, "streaming_short_link", "Een korte link: open hem en kopieer de volledige link"
        )
    player = links.player(body.link)
    if player is None:
        raise errors.fail(422, "streaming_link", "Deze link kan geen speler worden")
    pin = await spelers.add(session, user.id, body.link, body.title, player)
    if pin is None:
        raise errors.fail(409, "streaming_too_many", "Te veel spelers", max=spelers.MAX_PINS)
    return pin


@router.delete("/pins/{pin_id}", status_code=204)
async def remove_pin(pin_id: str, user: CurrentUser, session: Session):
    _no_guests(user)
    if not await spelers.remove(session, user.id, pin_id):
        raise errors.fail(404, "streaming_pin_not_found", "Deze speler bestaat niet (meer)")
    return Response(status_code=204)
