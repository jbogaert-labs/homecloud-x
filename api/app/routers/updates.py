"""Beheer → Over & updates (plugin `updates`, docs/updates.md). Alleen voor beheerders.

GET  /api/v1/updates             versie, commit, builddatum, wie bijwerkt, links, laatste status
GET  /api/v1/updates/releases    releases van GitHub (cache 15 min; ?vernieuwen=1 haalt opnieuw)
POST /api/v1/updates/start       zelfupdate naar een tag (alleen zonder ClusterForge)
GET  /api/v1/updates/log         de laatste regels van de laatste zelfupdate; met ?vanaf=<byte>
                                 alleen wat er sindsdien bijkwam (live uitvoer tijdens een update)
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app import updates
from app.config import Settings, get_settings
from app.errors import fail
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/updates", tags=["updates"])
Cfg = Annotated[Settings, Depends(get_settings)]
logger = logging.getLogger(__name__)


def _source_error(exc: updates.BronFout):
    """GitHub could not be reached or answered oddly. The technical cause (ConnectError, HTTP 503)
    goes to the log; the admin reads a sentence (review 22/12: "ConnectError" was on screen)."""
    logger.warning("Fetching the releases from GitHub failed: %s", exc)
    return fail(
        502,
        "updates_source",
        "De releases van GitHub ophalen lukte niet. Kijk of de server internet heeft en probeer "
        "het later opnieuw.",
    )


@router.get("")
async def overzicht(_: AdminUser, settings: Cfg) -> dict[str, Any]:
    return updates.overview(settings)


@router.get("/releases")
async def releases(_: AdminUser, vernieuwen: Annotated[bool, Query()] = False) -> dict[str, Any]:
    try:
        return await updates.releases(fresh=vernieuwen)
    except updates.BronFout as exc:
        raise _source_error(exc) from exc


class Start(BaseModel):
    tag: str = Field(min_length=1, max_length=64)


@router.post("/start", status_code=202)
async def start(body: Start, admin: AdminUser, settings: Cfg) -> dict[str, Any]:
    if settings.mode == "cluster":
        raise fail(409, "updates_managed", "Beheerd door ClusterForge: werk bij via ClusterForge")
    if updates.updater(settings) is None:
        raise fail(
            409,
            "updates_no_updater",
            "Geen zelfupdate hier (install.sh opnieuw draaien)",
        )
    if not updates.TAG_RE.match(body.tag) or updates.semver(body.tag) is None:
        raise fail(422, "updates_bad_tag", "Geen geldige versie")
    if updates.running(settings):
        raise fail(409, "updates_running", "Er loopt al een update")
    # Alleen een release die de bron echt heeft (en geen draft): nooit een willekeurige ref
    try:
        found = await updates.releases()
    except updates.BronFout as exc:
        raise _source_error(exc) from exc
    if not any(r["tag"] == body.tag for r in found["releases"]):
        raise fail(404, "updates_unknown_tag", "Die versie staat niet bij de releases")
    try:
        req = updates.request_update(settings, body.tag, admin.email)
    except OSError as exc:
        raise fail(500, "updates_write", "Kon de aanvraag niet wegschrijven") from exc
    return {"ok": True, "request": req}


@router.get("/log")
async def log(
    _: AdminUser,
    settings: Cfg,
    vanaf: Annotated[int | None, Query(ge=0)] = None,
) -> dict[str, Any]:
    if vanaf is None:
        tail = updates.log_since(settings, -1)
        return {**tail, "lines": tail["lines"][-200:], "running": updates.running(settings)}
    return {**updates.log_since(settings, vanaf), "running": updates.running(settings)}
