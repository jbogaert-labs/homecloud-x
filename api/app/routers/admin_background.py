"""Achtergrondwerk voor de beheerder (BACKLOG punt 55): per ronde die op één node tegelijk loopt
(app.singleton) welke node hem het laatst draaide, wanneer, hoe lang en of het lukte.

GET /api/v1/admin/background → {rounds: [BackgroundRound], node: de node die antwoordt}

Zo zie je in het cluster dat het slot werkt: elke ronde draait, maar op één node tegelijk, en
na een uitval neemt een andere het over. ClusterForge kan dezelfde lijst lezen.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select

from app.config import Settings, get_settings
from app.db import Session
from app.models import Setting
from app.security import AdminUser
from app.singleton import PREFIX, latest

router = APIRouter(prefix="/api/v1/admin/background", tags=["beheer"])


class BackgroundRound(BaseModel):
    name: str
    node: str
    started_at: datetime
    seconds: float
    error: str | None = None
    # Cancelled (update, restart or plugin off): not a failure
    stopped: bool = False


class Background(BaseModel):
    rounds: list[BackgroundRound]
    node: str


@router.get("", response_model=Background)
async def background(
    _: AdminUser, session: Session, settings: Annotated[Settings, Depends(get_settings)]
) -> Background:
    rows = await session.scalars(select(Setting).where(Setting.key.startswith(PREFIX)))
    rounds = []
    for row in rows:
        name = row.key[len(PREFIX) :]
        v = dict(row.value) if isinstance(row.value, dict) else {}
        # This node's latest round may be newer than the row (an unchanged outcome is written
        # at most every few minutes, app.singleton.RECORD_EVERY_S)
        mine = latest(settings, name)
        if mine is not None and str(mine["started_at"]) > str(v.get("started_at") or ""):
            v = dict(mine)
        if str(v.get("error") or "").startswith("CancelledError"):
            # Recorded before rounds knew "stopped" (webcheck 20/12)
            v["error"], v["stopped"] = None, True
        try:
            rounds.append(BackgroundRound(name=name, **v))
        except (TypeError, ValueError):
            continue  # een oude of kapotte waarde: overslaan
    rounds.sort(key=lambda r: r.name)
    return Background(rounds=rounds, node=settings.node_name)
