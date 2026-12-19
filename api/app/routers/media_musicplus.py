"""Muziek zoals Plexamp (19-12, app/media/musicplus.py): sterren en radio. Per gebruiker en
profiel; media uit: 503 media_off.

PUT  /api/v1/media/ratings/{kind}/{target}  RatingIn {stars 0-5} → {stars} (kind track | album |
                                            artist; 0 haalt de sterren weg)
POST /api/v1/media/ratings/lookup           RatingLookup {kind, targets} → {target: stars}
GET  /api/v1/media/radio                    ?mode=artist|track|library|favorites&seed= → Radio
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app import errors
from app.config import Settings, get_settings
from app.db import Session
from app.media import items as media_items
from app.media import musicplus, runtime
from app.media import viewer as media_viewer
from app.security import CurrentUser

router = APIRouter(
    prefix="/api/v1/media", tags=["media"], dependencies=[Depends(media_viewer.resolve)]
)

Config = Annotated[Settings, Depends(get_settings)]


@router.put("/ratings/{kind}/{target}")
async def rate(
    kind: musicplus.RatingKind,
    target: str,
    body: musicplus.RatingIn,
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
) -> dict[str, int]:
    runtime.require(request)
    if user.role == "guest":
        raise errors.fail(403, "guest", "Niet voor gasten")
    reader = media_items.Reader(session, settings, user)
    return {"stars": await musicplus.set_rating(reader, kind, target, body.stars)}


@router.post("/ratings/lookup")
async def lookup(
    body: musicplus.RatingLookup,
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
) -> dict[str, int]:
    runtime.require(request)
    reader = media_items.Reader(session, settings, user)
    return await musicplus.ratings(reader, body.kind, body.targets)


@router.get("/radio", response_model=musicplus.Radio)
async def radio(
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
    mode: musicplus.RadioMode = "library",
    seed: Annotated[str | None, Query(max_length=255)] = None,
):
    runtime.require(request)
    reader = media_items.Reader(session, settings, user)
    return await musicplus.radio(reader, mode, seed)
