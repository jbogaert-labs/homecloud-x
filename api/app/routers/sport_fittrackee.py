"""Overnemen uit FitTrackee (app/sport/fittrackee.py), plugin sport.

POST   /api/v1/sport/fittrackee   {url, email, password} → 202 de stand (409 als het al loopt)
GET    /api/v1/sport/fittrackee   de stand van het laatste overnemen (null als er geen is)

Het overnemen loopt op de achtergrond; de pagina vraagt elke paar seconden de stand op. Het
wachtwoord gaat alleen naar FitTrackee en wordt niet bewaard.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app import errors, vertaal
from app.config import Settings, get_settings
from app.routers.photos import owner_only
from app.security import CurrentUser
from app.sport import fittrackee

router = APIRouter(
    prefix="/api/v1/sport/fittrackee", tags=["sport"], dependencies=[Depends(vertaal.taal)]
)


class FtIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=500, repr=False)


class FtState(BaseModel):
    state: str
    message: str
    total: int
    done: int
    new: int
    linked: int
    updated: int
    manual: int
    failed: int
    gear: int
    photos: int
    version: str
    errors: list[str]
    started_at: datetime
    finished_at: datetime | None


def _state(request: Request, view: dict) -> FtState:
    """The state, with the stored Dutch texts in English for an English client (vertaal.py)."""
    view = {
        **view,
        "message": vertaal.for_request(request, view["message"]) or "",
        "errors": [vertaal.for_request(request, e) or e for e in view["errors"]],
    }
    return FtState(**view)


@router.get("")
async def ft_state(user: CurrentUser, request: Request) -> FtState | None:
    owner_only(user)
    job = fittrackee.JOBS.get(user.id)
    return _state(request, job.view()) if job else None


@router.post("", status_code=202)
async def ft_start(
    body: FtIn,
    user: CurrentUser,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> FtState:
    owner_only(user)
    if fittrackee.running(user.id):
        raise errors.fail(409, "sport_ft_running", "Het overnemen uit FitTrackee loopt al")
    try:
        job = fittrackee.start(
            settings,
            user.id,
            body.url,
            body.email,
            body.password,
            allow_lan=user.role == "admin",
        )
    except fittrackee.FtError as exc:
        raise errors.fail(422, "sport_ft_url", f"FitTrackee: {exc}") from None
    return _state(request, job.view())
