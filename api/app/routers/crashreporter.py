"""Beheer → Crashreporter (app/crashreporter.py). Alles behalve /client alleen voor beheerders.

GET    /api/v1/crashreporter          instellingen, systeeminfo, de crashes (nieuwste eerst)
PUT    /api/v1/crashreporter/config   aan/uit, en of fouten uit de browser meetellen
GET    /api/v1/crashreporter/export   alles als bestand (?format=txt of json)
DELETE /api/v1/crashreporter          alle crashes van deze node wissen
POST   /api/v1/crashreporter/test     een testcrash, om te zien dat het werkt
POST   /api/v1/crashreporter/client   een fout uit de web-app (elke ingelogde gebruiker)
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from app import __version__, updates
from app.config import Settings, get_settings
from app.crashreporter import REPORTER, install_label, report_text
from app.security import AdminUser, CurrentUser, RateLimiter

router = APIRouter(prefix="/api/v1/crashreporter", tags=["crashreporter"])
Cfg = Annotated[Settings, Depends(get_settings)]

# De publieke repo voor bugmeldingen als de plugin updates geen eigen bron heeft
PUBLIC_REPO = "jbogaert-labs/homecloud-x"
# Fouten uit de browser: een kapotte pagina kan in een lus blijven melden
client_limiter = RateLimiter(limit=20, window_seconds=600)


def system_info(settings: Settings) -> dict[str, Any]:
    try:
        upd = updates.overview(settings)
    except Exception:  # noqa: BLE001 - zonder de plugin updates: de vaste repo
        upd = {}
    repo = upd.get("releases_repo") or PUBLIC_REPO
    commit = settings.commit or (upd.get("commit") or "")
    return {
        "version": __version__,
        "commit": commit[:12],
        "build_date": settings.build_date or upd.get("build_date", ""),
        "mode": settings.mode,
        "node": settings.node_name,
        "python": sys.version.split()[0],
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "repo": repo,
        "install": install_label(settings.mode, bool(upd.get("self_update"))),
        "issues_url": f"https://github.com/{repo}/issues/new",
    }


@router.get("")
async def overview(
    _: AdminUser, settings: Cfg, limit: Annotated[int, Query(ge=1, le=500)] = 200
) -> dict[str, Any]:
    entries = REPORTER.entries()
    counts = {kind: sum(1 for e in entries if e.get("kind") == kind) for kind in ("server", "web")}
    return {
        "config": dict(REPORTER.config),
        "system": system_info(settings),
        "total": len(entries),
        "counts": counts,
        "entries": entries[:limit],
    }


class Config(BaseModel):
    enabled: bool | None = None
    client: bool | None = None


@router.put("/config")
async def config(body: Config, _: AdminUser) -> dict[str, Any]:
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    return {"config": REPORTER.save_config(**changes)}


@router.get("/export")
async def export(
    _: AdminUser, settings: Cfg, format: Annotated[Literal["txt", "json"], Query()] = "txt"
) -> Response:
    info = system_info(settings)
    info.pop("issues_url", None)
    entries = REPORTER.entries()
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    if format == "json":
        body = json.dumps({"system": info, "entries": entries}, ensure_ascii=False, indent=2)
        media = "application/json"
    else:
        body = report_text(info, entries)
        media = "text/plain; charset=utf-8"
    name = f"crashreport-{settings.node_name}-{stamp}.{format}"
    return Response(
        body, media_type=media, headers={"content-disposition": f'attachment; filename="{name}"'}
    )


@router.delete("")
async def clear(_: AdminUser) -> dict[str, int]:
    return {"removed": REPORTER.clear()}


@router.post("/test")
async def test(admin: AdminUser) -> dict[str, Any]:
    try:
        raise RuntimeError("Testcrash vanuit Beheer → Crashreporter")
    except RuntimeError as exc:
        import traceback

        entry = REPORTER.record(
            "server",
            f"Testcrash door {admin.email.split('@')[0]}",
            detail="".join(traceback.format_exception(exc)),
            source="crashreporter.test",
            level="ERROR",
        )
    return {"ok": entry is not None, "entry": entry}


class ClientCrash(BaseModel):
    message: str = Field(max_length=2000)
    stack: str = Field(default="", max_length=20_000)
    url: str = Field(default="", max_length=500)
    source: str = Field(default="", max_length=200)
    user_agent: str = Field(default="", max_length=500)


@router.post("/client", status_code=204)
async def client(body: ClientCrash, request: Request, user: CurrentUser) -> Response:
    if REPORTER.config["enabled"] and REPORTER.config["client"]:
        client_limiter.check(f"u{user.id}")
        # Alleen het pad: de query van een pagina kan zeggen wat iemand zocht
        url = body.url.split("?", 1)[0].split("#", 1)[0]
        REPORTER.record(
            "web",
            body.message,
            detail=body.stack,
            source=body.source or "browser",
            extra={
                "url": url,
                "user_agent": body.user_agent or request.headers.get("user-agent", ""),
            },
        )
    return Response(status_code=204)
