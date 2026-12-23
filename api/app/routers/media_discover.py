"""Media zoals Plex (19-12, app/media/discover.py): Op mijn lijst, Meer zoals dit, genres,
Verras me en de kijkgeschiedenis. Alles met de toegang van Keuze 4 en het profiel van de vraag
(media_viewer.resolve); media uit: 503 media_off.

GET    /api/v1/media/home/more                     → HomeMore (Op mijn lijst, Best beoordeeld,
                                                     Omdat je … keek)
GET    /api/v1/media/items/{node_id}/about         → About (genres, score, makers, Meer zoals dit)
GET    /api/v1/media/shows/{show_id}/about         → About
GET    /api/v1/media/libraries/{id}/genres         → [GenreCount]
GET    /api/v1/media/watchlist                     → [Card]
PUT    /api/v1/media/watchlist/{kind}/{id}         → WatchlistState (kind item | show)
DELETE /api/v1/media/watchlist/{kind}/{id}         → WatchlistState
GET    /api/v1/media/surprise                      ?library_id=&genre=&max_minutes=&unwatched=
                                                   → Card | null
GET    /api/v1/media/history                       ?before= → CardPage (next: de tijd, ISO)
GET    /api/v1/media/history/stats                 ?year= → HistoryStats
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from app import errors, thuis
from app.config import Settings, get_settings
from app.db import Session
from app.media import discover, runtime
from app.media import items as media_items
from app.media import viewer as media_viewer
from app.media.types import Card, CardPage
from app.security import CurrentUser

router = APIRouter(
    prefix="/api/v1/media", tags=["media"], dependencies=[Depends(media_viewer.resolve)]
)

Config = Annotated[Settings, Depends(get_settings)]
Kind = Literal["item", "show"]


def _reader(session, settings: Settings, user) -> media_items.Reader:
    return media_items.Reader(session, settings, user)


@router.get("/home/more", response_model=discover.HomeMore)
async def home_more(user: CurrentUser, request: Request, session: Session, settings: Config):
    runtime.require(request)
    return await discover.home_more(_reader(session, settings, user))


@router.get("/items/{node_id}/about", response_model=discover.About)
async def item_about(
    node_id: uuid.UUID, user: CurrentUser, request: Request, session: Session, settings: Config
):
    runtime.require(request)
    return await discover.about_item(_reader(session, settings, user), node_id)


@router.get("/shows/{show_id}/about", response_model=discover.About)
async def show_about(
    show_id: uuid.UUID, user: CurrentUser, request: Request, session: Session, settings: Config
):
    runtime.require(request)
    return await discover.about_show(_reader(session, settings, user), show_id)


@router.get("/libraries/{library_id}/genres", response_model=list[discover.GenreCount])
async def library_genres(
    library_id: uuid.UUID, user: CurrentUser, request: Request, session: Session, settings: Config
):
    runtime.require(request)
    return await discover.genres(_reader(session, settings, user), library_id)


@router.get("/watchlist", response_model=list[Card])
async def watchlist(user: CurrentUser, request: Request, session: Session, settings: Config):
    runtime.require(request)
    return await discover.watchlist(_reader(session, settings, user))


@router.put("/watchlist/{kind}/{target}", response_model=discover.WatchlistState)
async def watchlist_add(
    kind: Kind,
    target: uuid.UUID,
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
):
    runtime.require(request)
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")
    on = await discover.watchlist_set(_reader(session, settings, user), kind, target, True)
    return discover.WatchlistState(on_watchlist=on)


@router.delete("/watchlist/{kind}/{target}", response_model=discover.WatchlistState)
async def watchlist_remove(
    kind: Kind,
    target: uuid.UUID,
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
):
    runtime.require(request)
    on = await discover.watchlist_set(_reader(session, settings, user), kind, target, False)
    return discover.WatchlistState(on_watchlist=on)


@router.get("/surprise", response_model=Card | None)
async def surprise(
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
    library_id: uuid.UUID | None = None,
    genre: Annotated[str | None, Query(max_length=60)] = None,
    max_minutes: Annotated[int | None, Query(ge=10, le=1000)] = None,
    unwatched: bool = True,
):
    """Verras me: één willekeurige film die past (eigen idee)."""
    runtime.require(request)
    return await discover.surprise(
        _reader(session, settings, user), library_id, genre, max_minutes, unwatched
    )


@router.get("/history", response_model=CardPage)
async def history(
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
    before: Annotated[str | None, Query(max_length=40)] = None,
):
    runtime.require(request)
    at = None
    if before:
        try:
            at = dt.datetime.fromisoformat(before)
        except ValueError:
            raise media_items.invalid_cursor() from None
    return await discover.history(_reader(session, settings, user), at)


@router.get("/history/stats", response_model=discover.HistoryStats)
async def history_stats(
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
    year: Annotated[int | None, Query(ge=1970, le=2200)] = None,
):
    runtime.require(request)
    return await discover.stats(_reader(session, settings, user), year or thuis.store.today().year)
