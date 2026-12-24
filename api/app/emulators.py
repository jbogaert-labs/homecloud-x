"""Emulators (plugin emulators, docs/emulators.md): spellen uit de bibliotheek Games spelen in de
browser met EmulatorJS.

- Welk systeem een spel is, volgt uit de extensie van de ROM (SYSTEMS). Een spel is een map of
  een los bestand direct in de bibliotheek (app/games.py); in een map telt het grootste bestand
  met een bekende extensie. Een zip of 7z telt als ROM als de naam ervoor het systeem verraadt
  (Pokemon.gba.zip): EmulatorJS pakt hem zelf uit.
- Spelen gaat met een speelticket (een kort JWT, typ "play"): de spelerpagina /emulator/ is een
  eigen document met Cross-Origin-Isolation (PPSSPP heeft threads en dus SharedArrayBuffer
  nodig) en heeft het token van de web-app niet. Het ticket hoort bij één gebruiker, één
  bibliotheek en één spel; elk verzoek controleert opnieuw of die gebruiker het spel nog ziet.
- Saves (het batterijgeheugen, .srm) en savestates (.state) komen in de bibliotheek zelf, in de
  map Saves/<gebruiker>/<spel>/ (SAVES_DIR telt niet als spel). Wie de bibliotheek alleen mag
  lezen, krijgt ze in zijn eigen Bestanden onder Games/Saves/<bibliotheek>/<spel>/. Elke keer
  bewaren is een nieuwe versie van hetzelfde bestand: zo blijft een oudere save terug te halen.

De emulatie zelf draait op het toestel van de speler (WebAssembly; beeld en shaders via WebGL op
diens gpu). De server levert alleen bestanden: geen gpu, geen transcoding.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors, security, vertaal
from app.config import Settings
from app.models import MediaLibrary, Node, User

PLUGIN = "emulators"
SAVES_DIR = "Saves"
# Eigen BIOS-bestanden (nooit meegeleverd): BIOS/<systeem>.<ext> in de bibliotheek, bv.
# BIOS/psx.bin of BIOS/nds.zip (bios7.bin, bios9.bin en firmware.bin samen). Zonder BIOS
# gebruiken de cores hun eigen vervanging (HLE), wat voor de meeste spellen volstaat.
BIOS_DIR = "BIOS"
# Een ROM die naar andere bestanden verwijst (.cue → de .bin-sporen, .m3u → de schijven): die
# bestanden in dezelfde map gaan mee (EJS_externalFiles), tot dit totaal
COMPANION_EXT = (".cue", ".ccd", ".m3u")
MAX_COMPANIONS = 64
MAX_COMPANION_BYTES = 4 << 30
OWN_SAVES = ("Games", "Saves")  # in de eigen Bestanden, als de bibliotheek alleen-lezen is
TICKET_MINUTES = 12 * 60
SaveKind = Literal["srm", "state"]
SAVE_KINDS: tuple[str, ...] = ("srm", "state")
MAX_SAVE = 64 << 20  # een PSP-savestate is ±30 MB; meer is geen save


@dataclass(frozen=True)
class System:
    id: str  # zoals de web-app het toont (gba, psp, …)
    name: str
    core: str  # de core van EmulatorJS (EJS_core)
    threads: bool = False  # heeft SharedArrayBuffer nodig (alleen ppsspp)


_SYS = {
    s.id: s
    for s in (
        System("gba", "Game Boy Advance", "mgba"),
        System("gb", "Game Boy (Color)", "mgba"),
        System("nes", "NES", "fceumm"),
        System("snes", "Super Nintendo", "snes9x"),
        System("segaMD", "Mega Drive / Genesis", "genesis_plus_gx"),
        System("segaMS", "Master System", "genesis_plus_gx"),
        System("segaGG", "Game Gear", "genesis_plus_gx"),
        System("n64", "Nintendo 64", "mupen64plus_next"),
        System("nds", "Nintendo DS", "melonds"),
        System("psx", "PlayStation", "pcsx_rearmed"),
        System("psp", "PlayStation Portable", "ppsspp", threads=True),
    )
}

# Extensie (kleine letters, met punt) → systeem. .iso/.cso/.pbp zijn PSP: een PlayStation-schijf
# komt bijna altijd als .cue/.bin, .chd of .m3u (meerdere schijven).
SYSTEMS: dict[str, System] = {
    **dict.fromkeys((".gba",), _SYS["gba"]),
    **dict.fromkeys((".gb", ".gbc", ".sgb"), _SYS["gb"]),
    **dict.fromkeys((".nes", ".fds", ".unf", ".unif"), _SYS["nes"]),
    **dict.fromkeys((".sfc", ".smc", ".fig", ".swc", ".bs"), _SYS["snes"]),
    **dict.fromkeys((".md", ".gen", ".smd"), _SYS["segaMD"]),
    **dict.fromkeys((".sms",), _SYS["segaMS"]),
    **dict.fromkeys((".gg",), _SYS["segaGG"]),
    **dict.fromkeys((".n64", ".z64", ".v64"), _SYS["n64"]),
    **dict.fromkeys((".nds",), _SYS["nds"]),
    **dict.fromkeys((".cue", ".chd", ".m3u", ".ccd", ".ecm"), _SYS["psx"]),
    **dict.fromkeys((".iso", ".cso", ".pbp"), _SYS["psp"]),
}
ARCHIVES = (".zip", ".7z")


def system_of(name: str) -> System | None:
    """Het systeem van een bestand op naam, of None. Pokemon.gba.zip telt als GBA."""
    low = name.lower()
    for ext in ARCHIVES:
        if low.endswith(ext):
            low = low[: -len(ext)]
            break
    dot = low.rfind(".")
    return SYSTEMS.get(low[dot:]) if dot > 0 else None


# Hoe sterk een extensie als "het spel" telt als er meerdere in een map staan: een .cue wint van
# de .bin-sporen ernaast, een .m3u van de losse .cue's (meerdere schijven)
_PREFER = {".m3u": 3, ".cue": 2, ".ccd": 2}


def pick_rom(files: list[tuple[uuid.UUID, str, int]]) -> tuple[uuid.UUID, System] | None:
    """Uit de bestanden van een spel (id, naam, grootte) de ROM: de voorkeursextensie, anders
    het grootste bestand met een bekend systeem."""
    best: tuple[tuple[int, int], uuid.UUID, System] | None = None
    for node_id, name, size in files:
        system = system_of(name)
        if system is None:
            continue
        ext = name.lower().rsplit(".", 1)[-1]
        rank = (_PREFER.get(f".{ext}", 0), size or 0)
        if best is None or rank > best[0]:
            best = (rank, node_id, system)
    return (best[1], best[2]) if best else None


def is_saves_dir(name: str) -> bool:
    """Saves en BIOS zijn mappen van de emulators, geen spellen."""
    return name.lower() in (SAVES_DIR.lower(), BIOS_DIR.lower())


def needs_companions(rom_name: str) -> bool:
    return rom_name.lower().endswith(COMPANION_EXT)


def bios_match(system: System, name: str) -> bool:
    """BIOS/<systeem-id of core>.<ext>, zonder op hoofdletters te letten."""
    stem = name.lower().rsplit(".", 1)[0]
    return stem in (system.id.lower(), system.core.lower())


# -- Speeltickets ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Ticket:
    user_id: uuid.UUID
    library_id: uuid.UUID
    game_id: uuid.UUID


def make_ticket(settings: Settings, t: Ticket) -> str:
    claims = {
        "sub": str(t.user_id),
        "lib": str(t.library_id),
        "game": str(t.game_id),
        "typ": "play",
    }
    return security._encode(settings, claims, TICKET_MINUTES)


def read_ticket(settings: Settings, token: str) -> Ticket:
    claims = security._decode(settings, token, "play")
    try:
        return Ticket(uuid.UUID(claims["sub"]), uuid.UUID(claims["lib"]), uuid.UUID(claims["game"]))
    except (KeyError, ValueError) as e:
        raise errors.fail(401, "invalid_token", "Ongeldig of verlopen token") from e


# -- De save-map ------------------------------------------------------------------------------

_UNSAFE = re.compile(r"[\\/:*?\"<>|\x00-\x1f]")


def safe_name(name: str) -> str:
    name = _UNSAFE.sub(" ", name).strip(" .")
    return name[:120] or vertaal.pick("Zonder naam", "Untitled")


def player_folder(user: User) -> str:
    """De map per speler: het deel van het e-mailadres voor de @ (blijft hetzelfde als de
    weergavenaam verandert)."""
    return safe_name(user.email.split("@", 1)[0])


def game_folder(game_name: str) -> str:
    """De map per spel: de naam zonder de extensie van een los ROM-bestand."""
    if system_of(game_name) is not None:
        stem = game_name
        for ext in ARCHIVES:
            if stem.lower().endswith(ext):
                stem = stem[: -len(ext)]
        game_name = stem.rsplit(".", 1)[0] or game_name
    return safe_name(game_name)


def save_name(game_name: str, kind: str) -> str:
    return f"{game_folder(game_name)}.{kind}"


async def find_dir(session: AsyncSession, parent_id: uuid.UUID, name: str) -> Node | None:
    from app.routers import files as files_router

    found = await files_router.sibling(session, parent_id, name)
    return found if found is not None and found.kind == "dir" else None


async def walk(session: AsyncSession, start: Node, parts: tuple[str, ...]) -> Node | None:
    """De map onder start langs deze namen, of None als er een ontbreekt (niets aanmaken)."""
    node: Node | None = start
    for part in parts:
        assert node is not None
        node = await find_dir(session, node.id, part)
        if node is None:
            return None
    return node


async def ensure(session: AsyncSession, start: Node, parts: tuple[str, ...]) -> Node:
    """De map onder start langs deze namen; wat ontbreekt, komt erbij (van de eigenaar van
    start, zoals een map die iemand in een gedeelde map maakt)."""
    from app.routers import files as files_router

    node = start
    for part in parts:
        found = await files_router.sibling(session, node.id, part)
        if found is not None and found.kind == "dir":
            node = found
            continue
        name = part if found is None else await files_router.free_name(session, node.id, part)
        child = Node(parent_id=node.id, owner_id=node.owner_id, name=name, kind="dir")
        session.add(child)
        await session.flush()
        node = child
    return node


@dataclass
class SavePlace:
    """Waar de saves van deze speler voor dit spel staan: de start (de bibliotheek of de eigen
    hoofdmap) en de mappen eronder."""

    start: Node
    parts: tuple[str, ...]
    in_library: bool


def save_place(
    user: User,
    library: MediaLibrary,
    root: Node,
    own_root: Node | None,
    can_write: bool,
    game_name: str,
) -> SavePlace | None:
    if can_write:
        return SavePlace(root, (SAVES_DIR, player_folder(user), game_folder(game_name)), True)
    if own_root is None:
        return None
    parts = (*OWN_SAVES, safe_name(library.name), game_folder(game_name))
    return SavePlace(own_root, parts, False)


async def save_file(
    session: AsyncSession, place: SavePlace, game_name: str, kind: str
) -> Node | None:
    folder = await walk(session, place.start, place.parts)
    if folder is None:
        return None
    from app.routers import files as files_router

    found = await files_router.sibling(session, folder.id, save_name(game_name, kind))
    return found if found is not None and found.kind == "file" else None


async def companions(session: AsyncSession, game: Node, rom: Node) -> list[Node]:
    """De andere bestanden naast een .cue/.m3u in de map van het spel (geen hoesjes)."""
    if game.kind != "dir" or not needs_companions(rom.name):
        return []
    from app.games import is_cover

    rows = await session.scalars(
        select(Node)
        .where(
            Node.parent_id == game.id,
            Node.kind == "file",
            Node.deleted_at.is_(None),
            Node.id != rom.id,
        )
        .order_by(func.lower(Node.name))
        .limit(MAX_COMPANIONS + 1)
    )
    out = [n for n in rows if not is_cover(n.name)]
    if len(out) > MAX_COMPANIONS or sum(n.size or 0 for n in out) > MAX_COMPANION_BYTES:
        return []
    return out


async def bios_file(session: AsyncSession, root: Node, system: System) -> Node | None:
    folder = await find_dir(session, root.id, BIOS_DIR)
    if folder is None:
        return None
    rows = await session.scalars(
        select(Node).where(
            Node.parent_id == folder.id, Node.kind == "file", Node.deleted_at.is_(None)
        )
    )
    return next((n for n in rows if bios_match(system, n.name)), None)


async def rom_files(session: AsyncSession, game: Node) -> list[tuple[uuid.UUID, str, int]]:
    """Kandidaten voor de ROM: het bestand zelf, of de bestanden direct in de map van het spel."""
    if game.kind == "file":
        return [(game.id, game.name, game.size or 0)]
    rows = await session.execute(
        select(Node.id, Node.name, Node.size)
        .where(Node.parent_id == game.id, Node.kind == "file", Node.deleted_at.is_(None))
        .order_by(func.lower(Node.name))
        .limit(500)
    )
    return [(r.id, r.name, r.size or 0) for r in rows]
