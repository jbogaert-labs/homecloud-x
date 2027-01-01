"""Energy (plugin energie, docs/energie.md): solar, use in the house and the grid, read from Home
Assistant.

    GET /api/v1/energie/nu            → the picture of now: {status, at, zon_w, huis_w, afname_w,
                                        injectie_w, readings: {part: {state, value, at, ...}}}
    GET /api/v1/energie/instellingen  → admin: {config, ha: {configured}, roles}
    PUT /api/v1/energie/instellingen  → admin: which sensor plays which part
    GET /api/v1/energie/sensoren      → admin: the sensors of Home Assistant to choose from, each
                                        with its value and unit now

`status` of /nu: "ok", "onvolledig" (a sensor has no current value: its number is left out),
"onbereikbaar" (Home Assistant did not answer, or refused the token: no numbers at all),
"geen_sensoren" or "niet_ingesteld". The house has one installation: every signed-in user sees
it, only an admin sets it up.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.db import Session
from app.energie import ha, instellingen, nu
from app.errors import fail
from app.security import AdminUser, CurrentUser

router = APIRouter(prefix="/api/v1/energie", tags=["energie"])


class ConfigIn(BaseModel):
    sensoren: dict[str, str] = Field(default_factory=dict)
    max_leeftijd_s: int = Field(instellingen.DEFAULT_MAX_AGE, ge=30, le=3600)
    zelfde_meter: bool = True
    zon_stil_is_nul: bool = False


def _settings(cfg: dict[str, Any]) -> dict[str, Any]:
    return {
        "config": cfg,
        "ha": {"configured": ha.configured()},
        "roles": [{"id": role, "kind": kind} for role, kind in instellingen.ROLES.items()],
    }


@router.get("/nu")
async def now(session: Session, user: CurrentUser) -> dict[str, Any]:
    return await nu.snapshot(session)


@router.get("/instellingen")
async def settings(session: Session, admin: AdminUser) -> dict[str, Any]:
    return _settings(await instellingen.read(session))


@router.put("/instellingen")
async def save(session: Session, admin: AdminUser, body: ConfigIn) -> dict[str, Any]:
    for role, entity_id in body.sensoren.items():
        if role not in instellingen.ROLES:
            raise fail(422, "energie_rol", "Onbekend onderdeel", role=role)
        if entity_id and not ha.ENTITY.match(entity_id):
            raise fail(422, "energie_sensor", "Dit is geen sensor van Home Assistant", role=role)
    cfg = await instellingen.save(session, body.model_dump())
    nu.forget()
    return _settings(cfg)


@router.get("/sensoren")
async def sensors(admin: AdminUser) -> dict[str, Any]:
    try:
        found, at = await ha.sensors()
    except ha.HaError as e:
        raise fail(502, e.code, str(e)) from None
    return {
        "at": at.isoformat(),
        "items": [
            {
                "entity_id": r.entity_id,
                "name": r.name,
                "kind": r.kind,
                "state": r.raw,
                "value": r.value,
                "unit": r.unit,
                "device_class": r.device_class,
                "state_class": r.state_class,
                "at": r.reported.isoformat() if r.reported else None,
                "age_s": max(0, int((at - r.reported).total_seconds())) if r.reported else None,
            }
            for r in found
        ],
    }
