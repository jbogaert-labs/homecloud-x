"""Emulators (plugin emulators, docs/emulators.md): spelen in de browser met EmulatorJS.

Twee routers, alleen gekoppeld als de plugin aan staat:

- `router` (/api/v1/emulators):
  - POST /play {game_id} → {url}: een speelticket (app/emulators.py) voor dit spel, en het adres
    van de spelerpagina met het ticket in de #.
  - GET /session/{ticket} → wat de spelerpagina nodig heeft (systeem, core, opties, saves).
  - GET /session/{ticket}/file/{id}/{naam} → de ROM, een bestand dat erbij hoort (.bin naast
    een .cue) of de eigen BIOS. De naam staat in het adres omdat EmulatorJS het bestand in zijn
    bestandssysteem zo noemt (en de core kiest op de extensie).
  - GET|PUT /session/{ticket}/save/{srm|state} → de save of de savestate van deze speler.
- `player` (/emulator/): de spelerpagina (app/emulator_player/) en de bestanden van EmulatorJS
  (data_dir/plugins/emulators/<versie>/data/). Een eigen document met Cross-Origin-Isolation
  (COOP same-origin, COEP require-corp): PPSSPP draait met threads en heeft SharedArrayBuffer
  nodig. Een eigen CSP: de cores komen als blob-script en WebAssembly binnen; geen verbindingen
  naar buiten (de CDN-terugval van EmulatorJS blijft zo dicht).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

import anyio
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel

from app import emulators, errors, plugins, vertaal
from app.config import Settings, get_settings
from app.db import Session
from app.media import library as media_library
from app.models import MediaLibrary, Node, User
from app.routers import files as files_router
from app.security import CurrentUser, active_user

Cfg = Annotated[Settings, Depends(get_settings)]
router = APIRouter(
    prefix="/api/v1/emulators", tags=["emulators"], dependencies=[Depends(vertaal.taal)]
)
player = APIRouter()

PLAYER_DIR = Path(__file__).resolve().parent.parent / "emulator_player"
PLAYER_FILES = {
    "": "index.html",
    "index.html": "index.html",
    "player.js": "player.js",
    "player.css": "player.css",
}
# 'unsafe-eval': de Emscripten-lijm van EmulatorJS (cwrap, de 7z-uitpakker) bouwt functies met
# eval. Alleen op deze pagina; ze laadt niets van buiten en draait geen HTML van gebruikers.
PLAYER_CSP = (
    "default-src 'self'; script-src 'self' blob: 'unsafe-eval' 'wasm-unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; "
    "font-src 'self' data:; connect-src 'self' blob: data:; worker-src 'self' blob:; "
    "object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'"
)
ISOLATION = {
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def _no_game() -> HTTPException:
    return errors.fail(404, "emulator_no_game", "Dit spel kan niet in de emulator")


@dataclass
class Found:
    user: User
    library: MediaLibrary
    can_edit: bool
    game: Node
    rom: Node
    system: emulators.System


async def _find(
    session: Session, user: User, game_id: uuid.UUID, library_id: uuid.UUID | None = None
) -> Found:
    """Het spel (direct in een bibliotheek Games die deze gebruiker ziet) met zijn ROM. Weg,
    niet meer gedeeld of geen ROM: 404."""
    game = await session.get(Node, game_id)
    if game is None or game.deleted_at is not None or game.parent_id is None:
        raise _no_game()
    seen = next(
        (
            s
            for s in await media_library.seen(session, user)
            if s.library.kind == "games"
            and s.library.root_id == game.parent_id
            and (library_id is None or s.library.id == library_id)
        ),
        None,
    )
    if seen is None or (game.kind == "dir" and emulators.is_saves_dir(game.name)):
        raise _no_game()
    picked = emulators.pick_rom(await emulators.rom_files(session, game))
    if picked is None:
        raise _no_game()
    rom = await session.get(Node, picked[0])
    if rom is None:
        raise _no_game()
    return Found(user, seen.library, seen.can_edit, game, rom, picked[1])


async def _from_ticket(session: Session, settings: Settings, ticket: str) -> Found:
    t = emulators.read_ticket(settings, ticket)
    user = await active_user(session, t.user_id)
    return await _find(session, user, t.game_id, t.library_id)


async def _place(session: Session, found: Found) -> emulators.SavePlace | None:
    root = await session.get(Node, found.library.root_id)
    own = await session.get(Node, found.user.root_id) if found.user.root_id else None
    if root is None:
        return None
    return emulators.save_place(
        found.user, found.library, root, own, found.can_edit, found.game.name
    )


class PlayIn(BaseModel):
    game_id: uuid.UUID


class PlayOut(BaseModel):
    url: str


@router.post("/play", response_model=PlayOut)
async def play(body: PlayIn, user: CurrentUser, session: Session, settings: Cfg) -> PlayOut:
    found = await _find(session, user, body.game_id)
    ticket = emulators.make_ticket(
        settings, emulators.Ticket(user.id, found.library.id, found.game.id)
    )
    return PlayOut(url=f"/emulator/#{ticket}")


class FileOut(BaseModel):
    name: str
    url: str
    size: int


class SessionOut(BaseModel):
    name: str
    system: str
    system_name: str
    core: str
    threads: bool
    rom: FileOut
    # Andere bestanden die de ROM nodig heeft (de .bin-sporen van een .cue), en de eigen BIOS
    extra: list[FileOut]
    bios: FileOut | None
    shader: str
    webgl2: bool
    # Waar de saves komen: "library" (Saves/<speler>/<spel> in de bibliotheek), "own" (eigen
    # Bestanden, Games/Saves/…) of None (nergens: alleen in de browser)
    saves_in: str | None
    has_srm: bool
    has_state: bool


def _file(ticket: str, node: Node) -> FileOut:
    url = f"/api/v1/emulators/session/{ticket}/file/{node.id}/{quote(node.name, safe='')}"
    return FileOut(name=node.name, url=url, size=node.size or 0)


async def _bios(session: Session, found: Found) -> Node | None:
    root = await session.get(Node, found.library.root_id)
    return await emulators.bios_file(session, root, found.system) if root else None


@router.get("/session/{ticket}", response_model=SessionOut)
async def session_info(ticket: str, session: Session, settings: Cfg) -> SessionOut:
    found = await _from_ticket(session, settings, ticket)
    place = await _place(session, found)
    has = {
        kind: place is not None
        and await emulators.save_file(session, place, found.game.name, kind) is not None
        for kind in emulators.SAVE_KINDS
    }
    extra = await emulators.companions(session, found.game, found.rom)
    bios = await _bios(session, found)
    options = plugins.options_of(await plugins.read(session), emulators.PLUGIN)
    return SessionOut(
        name=emulators.game_folder(found.game.name),
        system=found.system.id,
        system_name=found.system.name,
        core=found.system.core,
        threads=found.system.threads,
        rom=_file(ticket, found.rom),
        extra=[_file(ticket, n) for n in extra],
        bios=_file(ticket, bios) if bios else None,
        shader=str(options.get("shader") or "").strip(),
        webgl2=options.get("webgl2", True) not in (False, "false", "0", 0),
        saves_in=None if place is None else ("library" if place.in_library else "own"),
        has_srm=has["srm"],
        has_state=has["state"],
    )


@router.get("/session/{ticket}/file/{node_id}/{name}")
@router.head("/session/{ticket}/file/{node_id}/{name}", include_in_schema=False)
async def game_file(
    ticket: str,
    node_id: uuid.UUID,
    name: str,
    session: Session,
    settings: Cfg,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """Alleen de ROM, wat erbij hoort of de BIOS van dit spel; al de rest 404."""
    found = await _from_ticket(session, settings, ticket)
    allowed = {found.rom.id}
    if node_id not in allowed:
        allowed |= {n.id for n in await emulators.companions(session, found.game, found.rom)}
    if node_id not in allowed and (bios := await _bios(session, found)) is not None:
        allowed.add(bios.id)
    if node_id not in allowed:
        raise errors.fail(404, "not_found", "Niet gevonden")
    node = (await files_router.get_tree_access(session, found.user, node_id, "read")).node
    await session.close()
    response = await files_router.send_file(node, settings, if_none_match, False)
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


def _kind(kind: str) -> str:
    if kind not in emulators.SAVE_KINDS:
        raise errors.fail(404, "not_found", "Niet gevonden")
    return kind


@router.get("/session/{ticket}/save/{kind}")
async def get_save(
    ticket: str,
    kind: str,
    session: Session,
    settings: Cfg,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    _kind(kind)
    found = await _from_ticket(session, settings, ticket)
    place = await _place(session, found)
    node = await emulators.save_file(session, place, found.game.name, kind) if place else None
    if node is None:
        raise errors.fail(404, "emulator_no_save", "Nog geen save")
    await session.close()
    response = await files_router.send_file(node, settings, if_none_match, False)
    response.headers["Cache-Control"] = "no-store"
    return response


class SavedOut(BaseModel):
    saves_in: str
    size: int


@router.put("/session/{ticket}/save/{kind}", response_model=SavedOut)
async def put_save(
    ticket: str,
    kind: str,
    request: Request,
    session: Session,
    settings: Cfg,
    content_length: Annotated[int | None, Header()] = None,
) -> SavedOut:
    """Bewaart de save (of savestate): een nieuwe versie van Saves/<speler>/<spel>/<spel>.<kind>
    in de bibliotheek (wie er mag schrijven, op het quotum van de eigenaar) of in de eigen
    Bestanden. De vorige blijft als versie bewaard."""
    _kind(kind)
    found = await _from_ticket(session, settings, ticket)
    place = await _place(session, found)
    if place is None:
        raise errors.fail(403, "emulator_no_save_place", "Geen plek om saves te bewaren")
    if content_length is not None and content_length > emulators.MAX_SAVE:
        raise errors.fail(413, "too_large", "Bestand is te groot")
    owner = found.user
    if place.in_library and found.library.owner_id != found.user.id:
        lib_owner = await session.get(User, found.library.owner_id)
        if lib_owner is None:
            raise _no_game()
        owner = lib_owner
    blobs = files_router.store(settings)
    tmp, sha, size = await files_router.receive_body(
        session, settings, blobs, request, owner, found.user, content_length
    )
    try:
        if size > emulators.MAX_SAVE:
            raise errors.fail(413, "too_large", "Bestand is te groot")
        folder = await emulators.ensure(session, place.start, place.parts)
        await session.commit()
        guard = (
            files_router.writable(found.user.id, folder.id) if owner.id != found.user.id else None
        )
        await files_router.place_file(
            session,
            blobs,
            owner,
            folder,
            emulators.save_name(found.game.name, kind),
            "replace",
            sha,
            size,
            tmp,
            actor=found.user,
            guard=guard,
            tz=settings.timezone,
        )
    finally:
        await anyio.Path(tmp).unlink(missing_ok=True)
    return SavedOut(saves_in="library" if place.in_library else "own", size=size)


# -- De spelerpagina en EmulatorJS ----------------------------------------------------------


def _headers(response: Response) -> Response:
    response.headers["Content-Security-Policy"] = PLAYER_CSP
    for k, v in ISOLATION.items():
        response.headers[k] = v
    return response


@player.api_route("/emulator/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def player_file(path: str, request: Request, session: Session, settings: Cfg) -> Response:
    """De pagina zelf (index.html, player.js, player.css) uit het image; onder data/ de
    bestanden van EmulatorJS uit de download van de plugin."""
    from app.main import IMMUTABLE, _web_file  # pas hier: de kern importeert ons niet

    if path in PLAYER_FILES:
        name = PLAYER_FILES[path]
        response = _web_file(request, PLAYER_DIR / name, name)
        response.headers["Cache-Control"] = "no-cache"
        return _headers(response)
    if not path.startswith("data/"):
        raise errors.fail(404, "not_found", "Niet gevonden")
    state = (await plugins.read(session)).get(emulators.PLUGIN) or {}
    root = plugins.asset_dir(settings, emulators.PLUGIN, state.get("version") or "-")
    if root is None or not (root / "data" / "loader.js").is_file():
        raise errors.fail(404, "emulator_missing", "EmulatorJS is niet geïnstalleerd")
    root = root.resolve()
    if path in ("data/emulator.min.js", "data/emulator.min.css"):
        candidate = await anyio.to_thread.run_sync(_bundle, root, path)
    else:
        candidate = (root / path).resolve()
    if (
        not candidate.is_relative_to(root)
        or not candidate.is_file()
        or candidate.name.endswith((".gz", ".br"))
    ):
        raise errors.fail(404, "not_found", "Niet gevonden")
    response = _web_file(request, candidate, path)
    # De versie zit in het adres niet, maar wel in de map: no-cache met ETag (304) volstaat;
    # de cores (.data) zijn groot en veranderen alleen met een nieuwe versie van de plugin
    response.headers["Cache-Control"] = IMMUTABLE if candidate.suffix == ".data" else "no-cache"
    return _headers(response)


# De npm-uitgave van EmulatorJS heeft geen emulator.min.js: loader.js valt dan terug op de losse
# bestanden, maar pas na een 404 en een fout in de console. Eén keer samenvoegen (dezelfde
# volgorde als loader.js) geeft hetzelfde zonder die omweg.
_BUNDLE_ORDER = (
    "emulator.js",
    "nipplejs.js",
    "shaders.js",
    "storage.js",
    "gamepad.js",
    "GameManager.js",
    "socket.io.min.js",
    "compression.js",
)


def _bundle(root: Path, path: str) -> Path:
    out = root / path
    if out.is_file():
        return out
    if path.endswith(".css"):
        body = (root / "data" / "emulator.css").read_bytes()
    else:
        body = b"\n;\n".join((root / "data" / "src" / f).read_bytes() for f in _BUNDLE_ORDER)
    tmp = out.with_name(f".{out.name}.{uuid.uuid4().hex}")
    try:
        tmp.write_bytes(body)
        tmp.replace(out)
    except OSError:  # alleen-lezen: dan 404 en de terugval van loader.js
        tmp.unlink(missing_ok=True)
    return out
