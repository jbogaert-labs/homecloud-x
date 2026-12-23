"""Luisterstatistieken, slimme afspeellijsten en ListenBrainz (18-12). Media uit: 503
media_off; zonder login 401. De regels staan in app/media/listens.py en listenbrainz.py.

POST   /api/v1/media/listens                ListenIn → ListenOut {counted, reason}
                                            | 404 not_found | 429 rate_limited
DELETE /api/v1/media/listens                → 204 (de geschiedenis van dit profiel weg)
GET    /api/v1/media/listens/stats?days=    → ListenStats
GET    /api/v1/media/smart/{kind}?limit=&days=  → SmartList (most_played | forgotten | recent)
GET    /api/v1/media/listenbrainz           → LinkState
PUT    /api/v1/media/listenbrainz           LinkIn → LinkState | 422 listenbrainz_token
                                            | 503 listenbrainz_unreachable
DELETE /api/v1/media/listenbrainz           → 204

ListenBrainz koppelen kan alleen het account zelf (geen ander profiel, geen gast): het is een
dienst buiten het platform op naam van de eigenaar.
"""

from __future__ import annotations

import time
import uuid
from collections import deque
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app import errors
from app.config import Settings, get_settings
from app.db import Session
from app.media import items as media_items
from app.media import listenbrainz, listens, runtime
from app.media import viewer as media_viewer
from app.security import CurrentUser

router = APIRouter(
    prefix="/api/v1/media", tags=["media"], dependencies=[Depends(media_viewer.resolve)]
)

Config = Annotated[Settings, Depends(get_settings)]

RATE = 30  # meldingen per gebruiker per minuut (een album overslaan is nog geen 30)
WINDOW_S = 60.0
_calls: dict[uuid.UUID, deque[float]] = {}


def allow(user_id: uuid.UUID, at: float | None = None) -> bool:
    t = time.monotonic() if at is None else at
    q = _calls.setdefault(user_id, deque())
    while q and q[0] <= t - WINDOW_S:
        q.popleft()
    if len(q) >= RATE:
        return False
    q.append(t)
    if len(_calls) > 10_000:
        for key in [k for k, v in _calls.items() if not v or v[-1] <= t - WINDOW_S]:
            _calls.pop(key, None)
    return True


def _main_only(user) -> None:
    viewer = media_viewer.current()
    if user.role == "guest" or viewer.profile != media_viewer.MAIN or viewer.restricted:
        raise errors.fail(403, "forbidden", "Alleen het account zelf kan dit")


@router.post("/listens", response_model=listens.ListenOut)
async def listen(body: listens.ListenIn, user: CurrentUser, request: Request, session: Session):
    runtime.require(request)
    if not allow(user.id):
        raise errors.fail(
            429, "rate_limited", "Even te veel tegelijk", headers={"Retry-After": "60"}
        )
    profile = media_viewer.current().profile
    scrobble = profile == media_viewer.MAIN and await listenbrainz.linked(session, user.id)
    out = await listens.record(session, user, profile, body, scrobble=scrobble)
    if out.counted and scrobble:
        await listenbrainz.kick(session, user.id)
    await session.commit()
    return out


@router.delete("/listens", status_code=204)
async def forget(user: CurrentUser, request: Request, session: Session):
    runtime.require(request)
    await listens.forget(session, user, media_viewer.current().profile)
    await session.commit()
    return Response(status_code=204)


@router.get("/listens/stats", response_model=listens.ListenStats)
async def stats(
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
    days: Annotated[int, Query(ge=0, le=listens.DAYS_MAX)] = 30,
):
    runtime.require(request)
    reader = media_items.Reader(session, settings, user)
    return await listens.stats(reader, reader.profile, days)


@router.get("/smart/{kind}", response_model=listens.SmartList)
async def smart(
    kind: listens.Kind,
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
    limit: Annotated[int, Query(ge=1, le=listens.SMART_MAX)] = 100,
    days: Annotated[int, Query(ge=0, le=listens.DAYS_MAX)] = 0,
):
    runtime.require(request)
    reader = media_items.Reader(session, settings, user)
    return await listens.smart(reader, reader.profile, kind, limit=limit, days=days)


@router.get("/listenbrainz", response_model=listenbrainz.LinkState)
async def lb_state(user: CurrentUser, request: Request, session: Session):
    runtime.require(request)
    return await listenbrainz.state(session, user.id)


@router.put("/listenbrainz", response_model=listenbrainz.LinkState)
async def lb_connect(
    body: listenbrainz.LinkIn,
    user: CurrentUser,
    request: Request,
    session: Session,
    settings: Config,
):
    runtime.require(request)
    _main_only(user)
    await session.commit()  # geen transactie open terwijl we ListenBrainz vragen
    return await listenbrainz.connect(session, settings, user.id, body.token)


@router.delete("/listenbrainz", status_code=204)
async def lb_disconnect(user: CurrentUser, request: Request, session: Session):
    runtime.require(request)
    _main_only(user)
    await listenbrainz.disconnect(session, user.id)
    return Response(status_code=204)
