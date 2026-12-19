"""Muziek → Herkennen (plugin muziekherkenning, app/muziekherkenning).

GET    /api/v1/muziekherkenning               → {audd, acoustid, top}: wat ingesteld is
POST   /api/v1/muziekherkenning/herken?bron=opname|bestand
                                              body: het fragment zelf (audio/*, hooguit 10 MB)
                                              → {via, matches: [Match]}
POST   /api/v1/muziekherkenning/nummer/{node} → {via: acoustid, matches}: een bestand uit je
                                              bibliotheek of Bestanden (met AcoustID)
GET    /api/v1/muziekherkenning/geschiedenis  → [{id, at, title, artist, …}] (nieuwste eerst)
DELETE /api/v1/muziekherkenning/geschiedenis[/{id}]
GET    /api/v1/muziekherkenning/artiesten?q=  → [{mbid, name, detail}] (MusicBrainz)
GET    /api/v1/muziekherkenning/artiest/{mbid}
                                              → {artist, library_key, similar, top}
GET    /api/v1/muziekherkenning/artiest/{mbid}/radio
                                              → [Track]: een rij uit je eigen bibliotheek
GET    /api/v1/muziekherkenning/hoes/{release} → de voorkant (Cover Art Archive, bewaard)

Herkennen: met een token van AudD gaat het fragment naar AudD (ook een opname met ruis); zonder
token, of met bron=bestand als AcoustID een sleutel heeft, maakt de worker een vingerafdruk voor
AcoustID. Geen sleutel: 503 herkenning_uit. Een dienst onbereikbaar: 502 herkenning_bron, een
geweigerde sleutel 502 herkenning_sleutel, te snel 429 herkenning_te_snel, geen bruikbare audio
422 herkenning_onleesbaar.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
import uuid
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi import Path as PathParam
from sqlalchemy import select

from app import plugins
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.media import client as media_client
from app.media import errors as media_errors
from app.media import playlists
from app.media.providers import base as provider_base
from app.media.providers import caa, http
from app.media.types import Track
from app.models import Node
from app.muziekherkenning import bibliotheek, bronnen, geschiedenis, vingerafdruk
from app.security import CurrentUser
from app.storage import BlobStore

PLUGIN = "muziekherkenning"
router = APIRouter(
    prefix="/api/v1/muziekherkenning",
    tags=["muziekherkenning"],
    dependencies=[Depends(plugins.require(PLUGIN))],
)
Config = Annotated[Settings, Depends(get_settings)]
MBID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
Mbid = Annotated[str, PathParam(pattern=MBID)]
COVER_DIR = "hoezen"
EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


def _options() -> dict[str, Any]:
    opts = plugins.options_of(plugins.current(), PLUGIN)
    return {k: str(v or "").strip() for k, v in opts.items()}


def _fail_bron(exc: bronnen.BronFout):
    if exc.code == "sleutel":
        return fail(
            502,
            "herkenning_sleutel",
            "De sleutel van deze dienst werkt niet (of de gratis herkenningen zijn op)",
            dienst=exc.dienst,
        )
    if exc.code == "te_snel":
        return fail(
            429, "herkenning_te_snel", "Even te veel vragen; probeer zo opnieuw", dienst=exc.dienst
        )
    return fail(502, "herkenning_bron", "De dienst antwoordt nu niet", dienst=exc.dienst)


def _no_audio():
    return fail(422, "herkenning_onleesbaar", "Hierin staat geen bruikbare audio (of te kort)")


async def _with_library(session, user, matches: list[bronnen.Match]) -> list[dict[str, Any]]:
    found = await bibliotheek.find(session, user, [(m.title, m.artist) for m in matches])
    for m, ids in zip(matches, found, strict=True):
        m.in_library = ids
    return [m.as_dict() for m in matches]


async def _acoustid(path: Path, key: str) -> list[bronnen.Match]:
    try:
        fp, duration = await vingerafdruk.fingerprint(path)
    except vingerafdruk.Onleesbaar:
        raise _no_audio() from None
    except (
        media_client.WorkerBusy,
        media_client.WorkerDown,
        media_client.WorkerFailed,
        TimeoutError,
    ) as exc:
        raise media_errors.from_worker(exc) from None
    try:
        return await bronnen.acoustid(key, fp, duration)
    except bronnen.BronFout as exc:
        raise _fail_bron(exc) from None


@router.get("")
async def status(user: CurrentUser) -> dict[str, bool]:
    opts = _options()
    return {
        "audd": bool(opts.get("audd_token")),
        "acoustid": bool(opts.get("acoustid_key")),
        "top": bool(opts.get("listenbrainz_token")),
    }


async def _receive(request: Request, folder: Path) -> Path:
    """Het fragment uit de body naar een tijdelijk bestand (hooguit bronnen.MAX_CLIP)."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > bronnen.MAX_CLIP:
        raise fail(413, "too_large", "Een fragment is hooguit 10 MB")
    path = folder / "fragment"
    size = 0
    async with await anyio.open_file(path, "wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > bronnen.MAX_CLIP:
                raise fail(413, "too_large", "Een fragment is hooguit 10 MB")
            await f.write(chunk)
    if size < 1024:
        raise _no_audio()
    return path


@contextlib.asynccontextmanager
async def _workdir(settings: Settings):
    blobs = BlobStore(settings.blob_dir)
    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=blobs.tmp)))
    try:
        yield work
    finally:
        await anyio.to_thread.run_sync(_rmtree, work)


def _rmtree(path: Path) -> None:
    import shutil

    shutil.rmtree(path, ignore_errors=True)


@router.post("/herken")
async def recognize(
    request: Request,
    user: CurrentUser,
    session: Session,
    settings: Config,
    bron: Literal["opname", "bestand"] = "opname",
) -> dict[str, Any]:
    opts = _options()
    token, key = opts.get("audd_token", ""), opts.get("acoustid_key", "")
    # Een opname (ruis, een stukje): AudD als het kan. Een bestand: AcoustID als het kan.
    use_audd = bool(token) and (bron == "opname" or not key)
    if not use_audd and not key:
        raise fail(503, "herkenning_uit", "Stel eerst een sleutel in (Beheer → Plugins)")
    async with _workdir(settings) as work:
        path = await _receive(request, work)
        if use_audd:
            clip = await anyio.Path(path).read_bytes()
            try:
                matches = await bronnen.audd(token, clip)
            except bronnen.BronFout as exc:
                raise _fail_bron(exc) from None
        else:
            matches = await _acoustid(path, key)
    out = await _with_library(session, user, matches)
    if out:
        await geschiedenis.add(settings, user.id, out[0])
    return {"via": "audd" if use_audd else "acoustid", "matches": out}


@router.post("/nummer/{node_id}")
async def recognize_file(
    node_id: uuid.UUID, user: CurrentUser, session: Session, settings: Config
) -> dict[str, Any]:
    key = _options().get("acoustid_key", "")
    if not key:
        raise fail(503, "herkenning_uit", "Stel eerst een sleutel van AcoustID in")
    if node_id not in await playlists.readable(session, user, [node_id]):
        raise fail(404, "not_found", "Niet gevonden")
    blob = await session.scalar(select(Node.blob_id).where(Node.id == node_id))
    if not blob:
        raise fail(404, "not_found", "Niet gevonden")
    await session.commit()  # geen transactie open houden terwijl de worker werkt
    matches = await _acoustid(BlobStore(settings.blob_dir).path(blob), key)
    out = await _with_library(session, user, matches)
    if out:
        await geschiedenis.add(settings, user.id, out[0])
    return {"via": "acoustid", "matches": out}


@router.get("/geschiedenis")
async def history(user: CurrentUser, settings: Config) -> list[dict[str, Any]]:
    return await geschiedenis.items(settings, user.id)


@router.delete("/geschiedenis", status_code=204)
async def clear_history(user: CurrentUser, settings: Config) -> Response:
    await geschiedenis.remove(settings, user.id)
    return Response(status_code=204)


@router.delete("/geschiedenis/{entry_id}", status_code=204)
async def remove_history(
    user: CurrentUser,
    settings: Config,
    entry_id: Annotated[str, PathParam(pattern=r"^[0-9a-f]{32}$")],
) -> Response:
    await geschiedenis.remove(settings, user.id, entry_id)
    return Response(status_code=204)


async def _musicbrainz(settings: Settings, path: str, params: dict[str, str]) -> dict:
    url = f"{settings.media_musicbrainz_url.rstrip('/')}/ws/2/{path}"
    try:
        return await http.get_json("musicbrainz", url, params={**params, "fmt": "json"})
    except http.NotFound:
        raise fail(404, "not_found", "Niet gevonden") from None
    except provider_base.ProviderRate:
        raise fail(
            429,
            "herkenning_te_snel",
            "Even te veel vragen; probeer zo opnieuw",
            dienst="musicbrainz",
        ) from None
    except (provider_base.ProviderUnavailable, provider_base.ProviderAuth):
        raise fail(
            502, "herkenning_bron", "De dienst antwoordt nu niet", dienst="musicbrainz"
        ) from None


@router.get("/artiesten")
async def search_artists(
    user: CurrentUser, settings: Config, q: Annotated[str, Query(min_length=1, max_length=200)]
) -> list[dict[str, Any]]:
    from app.media.providers.musicbrainz import phrase

    body = await _musicbrainz(settings, "artist", {"query": f"artist:{phrase(q)}", "limit": "8"})
    return [vars(a) for a in bronnen.parse_artists(body)]


@router.get("/artiest/{mbid}")
async def artist(
    mbid: Mbid, user: CurrentUser, session: Session, settings: Config
) -> dict[str, Any]:
    mbid = mbid.lower()
    found = bronnen.parse_artist(await _musicbrainz(settings, f"artist/{mbid}", {}))
    if found is None:
        raise fail(404, "not_found", "Niet gevonden")
    token = _options().get("listenbrainz_token", "")
    try:
        similar = await bronnen.similar_artists(mbid)
        top = await bronnen.top_tracks(mbid, token) if token else []
    except bronnen.BronFout as exc:
        raise _fail_bron(exc) from None
    keys = await bibliotheek.library_artists(
        session, user, [found.name, *(s.name for s in similar)]
    )
    in_library = await bibliotheek.find(session, user, [(t.title, t.artist) for t in top])
    for t, ids in zip(top, in_library, strict=True):
        t.in_library = ids
    return {
        "artist": vars(found),
        "library_key": keys.get(found.name),
        "similar": [{**vars(s), "library_key": keys.get(s.name)} for s in similar],
        "top": [vars(t) for t in top],
    }


@router.get("/artiest/{mbid}/radio", response_model=list[Track])
async def artist_radio(
    mbid: Mbid,
    user: CurrentUser,
    session: Session,
    settings: Config,
    name: Annotated[str, Query(min_length=1, max_length=255)],
) -> list[Track]:
    try:
        similar = await bronnen.similar_artists(mbid.lower(), limit=20)
    except bronnen.BronFout as exc:
        raise _fail_bron(exc) from None
    return await bibliotheek.radio(session, user, name, [s.name for s in similar])


@router.get("/hoes/{release}")
async def cover(release: Mbid, user: CurrentUser, settings: Config) -> Response:
    """De voorkant van een release (Cover Art Archive), één keer opgehaald en bewaard."""
    release = release.lower()
    folder = plugins.state_dir(settings, geschiedenis.DIR) / COVER_DIR
    for ctype, ext in EXT.items():
        cached = anyio.Path(folder / f"{release}{ext}")
        if await cached.is_file():
            return _image(await cached.read_bytes(), ctype)
    missing = anyio.Path(folder / f"{release}.none")
    if await missing.is_file():
        raise fail(404, "not_found", "Geen voorkant")
    await anyio.Path(folder).mkdir(parents=True, exist_ok=True)
    try:
        fetched = await caa.CoverArt(settings).front(release)
    except http.NotFound:
        await missing.write_bytes(b"")
        raise fail(404, "not_found", "Geen voorkant") from None
    except (provider_base.ProviderRate, provider_base.ProviderUnavailable, ValueError):
        raise fail(502, "herkenning_bron", "De dienst antwoordt nu niet", dienst="caa") from None
    ctype = fetched.content_type.split(";")[0].strip()
    ext = EXT.get(ctype)
    if ext is None:
        raise fail(502, "herkenning_bron", "De dienst antwoordt nu niet", dienst="caa")
    tmp = folder / f".{release}.{os.getpid()}{ext}"
    await anyio.Path(tmp).write_bytes(fetched.body)
    await anyio.Path(tmp).rename(folder / f"{release}{ext}")
    return _image(fetched.body, ctype)


def _image(body: bytes, ctype: str) -> Response:
    return Response(
        body,
        media_type=ctype,
        headers={"Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"},
    )
