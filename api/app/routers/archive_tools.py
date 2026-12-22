"""Archieven op /tools (fase 10): inpakken als bestand in Bestanden, en uitpakken naar een map.
De gewone zip-download van een selectie (POST /api/v1/archive/link) blijft zoals hij is.

POST /api/v1/tools/archive/pack {ids, name, format}  -> 201 NodeOut
    De gekozen mappen en bestanden als één archief (zip, 7z, tar of tar.gz) naast het eerste gekozen
    item (of in je eigen hoofdmap, zoals bij omzetten: office_saveas.copy_target). In een zip
    worden tekst en documenten gecomprimeerd; wat al gecomprimeerd is (foto's, video, zip)
    gaat er zo in. Hooguit archive.MAX_ENTRIES items en MAX_PACK bytes.
POST /api/v1/tools/archive/extract {id, folder_id?, passwords?}  -> 201 NodeOut (de nieuwe map)
    Een zip, 7z, rar, tar, tar.gz, tgz, tar.bz2, tar.xz of tar.zst uitpakken in een nieuwe map
    naast het archief, met de naam van het archief zonder extensie ("foto's.zip" -> map "foto's";
    bestaat die al, dan "foto's (1)"). Met folder_id ("Uitpakken naar..."): in die map, waar je
    moet kunnen schrijven. Staat er in het archief bovenaan maar één map of bestand, dan komt dat
    er rechtstreeks in (zonder extra map eromheen); anders een map met de naam van het archief.
    Alleen gewone bestanden en mappen; links, apparaten en paden met ".." vallen weg, en een
    naam met / of \\ of stuurtekens wordt netjes gemaakt. Hooguit MAX_MEMBERS items en
    MAX_EXTRACT bytes uitgepakt (en het quotum van de eigenaar): wat groter blijkt (ook een
    zip-bom die over zijn eigen opgave heen gaat) stopt met 413.

Het lezen gebeurt in een eigen proces met grenzen (app/archive_work.py, app/apart.py): zip
en tar met de standaardbibliotheek (zipfile, tarfile), 7z,
rar en tar.zst met libarchive (app/libarchive.py, via ctypes), allemaal naar eigen
tijdelijke bestandsnamen: een naam uit het archief komt nooit op de schijf van de server.
Samen met de PDF-tools en het omzetten hooguit 2 tegelijk en 1 per gebruiker (pdf_tools.SLOTS,
anders 429).

Fouten: 403 read_only; 404 not_found, folder_not_found; 413 archive_too_big, no_room; 422
invalid_input, not_a_file, album, too_many, archive_unreadable, archive_password (nodig, of
fout), archive_too_many, archive_empty;
429 rate_limited.
"""

from __future__ import annotations

import re
import shutil
import tarfile
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, field_validator

from app import archive_work, errors, libarchive
from app.archive_work import MAX_MEMBERS, Fail, Member
from app.config import Settings, get_settings
from app.db import Session
from app.models import Blob, Node
from app.routers import archive
from app.routers.files import (
    Store,
    free_name,
    get_access,
    notify,
    one_out,
    place_file,
    room_left,
)
from app.routers.office_new import target_folder
from app.routers.office_saveas import copy_target
from app.routers.pdf_tools import SLOTS, _digest
from app.security import CurrentUser

router = APIRouter(prefix="/api/v1/tools/archive", tags=["tools"])

MAX_EXTRACT = 20 * 1024**3
MAX_PACK = 20 * 1024**3
# Zoveel moet er op de schijf van de server vrij blijven (de tijdelijke bestanden van uitpakken
# en inpakken staan naast de blob-opslag): een groot archief mag de opslag niet vol zetten
RESERVE = 2 * 1024**3
BLOCK = 1024 * 1024
ARCHIVE = re.compile(r"\.(zip|7z|rar|tar|tgz|tbz2?|txz|tzst|tar\.(gz|bz2|xz|zst))$", re.IGNORECASE)
# Al gecomprimeerd: in een zip gaan die er zonder nieuwe compressie in (sneller, even groot)
PACKED = re.compile(
    r"\.(jpe?g|png|gif|webp|avif|heic|heif|mp4|m4v|mkv|mov|webm|avi|mp3|m4a|aac|ogg|opus|"
    r"flac|zip|gz|tgz|bz2|xz|7z|rar|zst|docx|xlsx|pptx|odt|ods|odp|pdf|epub)$",
    re.IGNORECASE,
)


def _fail(code: str):
    if code == "archive_unreadable":
        return errors.fail(422, code, "Dit archief kon niet worden gelezen")
    if code == "archive_password":
        return errors.fail(422, code, "Dit archief heeft een (ander) wachtwoord nodig")
    if code == "archive_too_many":
        most = f"{MAX_MEMBERS:,}".replace(",", ".")
        return errors.fail(422, code, f"Te veel items in dit archief (hooguit {most})")
    if code == "archive_empty":
        return errors.fail(422, code, "Er staat niets in dit archief")
    if code == "archive_too_big":
        return errors.fail(413, code, "Uitgepakt is dit archief te groot")
    return errors.fail(422, "invalid_input", "Ongeldige invoer")


# --- Uitpakken -------------------------------------------------------------------------------


class Extract(BaseModel):
    id: uuid.UUID
    # "Uitpakken naar...": deze map in plaats van de map van het archief
    folder_id: uuid.UUID | None = None
    # Om te proberen als het archief een wachtwoord heeft
    passwords: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field([], max_length=20)

    @field_validator("passwords")
    @classmethod
    def _no_nul(cls, value: list[str]) -> list[str]:
        if any("\0" in v for v in value):
            raise ValueError("nul")
        return value


def single_top(members: list[Member]) -> bool:
    """Staat er bovenaan maar één map of bestand? (Dan geen extra map eromheen.)"""
    return len({m.parts[0] for m in members}) == 1


async def _mkdir(session, parent: Node, name: str) -> Node:
    folder = Node(parent_id=parent.id, owner_id=parent.owner_id, name=name, kind="dir")
    session.add(folder)
    await session.commit()
    return folder


@router.post("/extract", status_code=201)
async def extract(
    body: Extract,
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Een zip of tar uit Bestanden uitpakken in een nieuwe map ernaast."""
    found = await get_access(session, user, body.id, "read")
    node = found.node
    if node.kind != "file" or not node.blob_id:
        raise errors.fail(422, "not_a_file", "Alleen bestanden")
    blob = await session.get(Blob, node.blob_id)
    if blob is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    if body.folder_id is None:
        target = await copy_target(session, user, node)
    else:
        target = await target_folder(session, user, body.folder_id)
    room = await room_left(session, target.owner)
    limit = MAX_EXTRACT if room is None else min(MAX_EXTRACT, room)
    name = ARCHIVE.sub("", node.name) or PurePosixPath(node.name).stem or "archief"
    await session.commit()

    SLOTS.check(user.id, "extract")
    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    # Uitpakken staat even dubbel op de schijf (tijdelijk en daarna in de opslag)
    disk = await anyio.to_thread.run_sync(free_space, Path(blobs.tmp)) // 2
    if disk < limit:
        limit, room = disk, None
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=blobs.tmp)))
    try:
        async with SLOTS.hold(user.id, "extract"):
            try:
                members = await archive_work.unpack_apart(
                    blobs.path(blob.sha256), work, limit, body.passwords
                )
            except Fail as e:
                if e.code == "archive_too_big" and room is not None and room < MAX_EXTRACT:
                    raise errors.fail(413, "no_room", "Niet genoeg ruimte") from None
                raise _fail(e.code) from None
        if not members:
            raise _fail("archive_empty")

        # Eén map voor het hele archief; daaronder de mappen zoals in het archief. Bij een
        # gekozen map met maar één item bovenaan in het archief: dat item rechtstreeks erin
        direct = body.folder_id is not None and single_top(members)
        if direct:
            top = None
            folders: dict[tuple[str, ...], Node] = {(): target.parent}
        else:
            top = await _mkdir(
                session, target.parent, await free_name(session, target.parent.id, name)
            )
            await notify(session, top, "node.created")
            folders = {(): top}

        async def folder_of(parts: tuple[str, ...]) -> Node:
            if parts in folders:
                return folders[parts]
            parent = await folder_of(parts[:-1])
            folders[parts] = await _mkdir(
                session, parent, await free_name(session, parent.id, parts[-1])
            )
            if parent is target.parent:  # de bovenste map bij rechtstreeks uitpakken
                await notify(session, folders[parts], "node.created")
            return folders[parts]

        for m in members:
            if m.is_dir:
                await folder_of(m.parts)
                continue
            parent = await folder_of(m.parts[:-1])
            sha, size = await _digest(m.tmp)
            placed = await place_file(
                session,
                blobs,
                target.owner,
                parent,
                m.parts[-1],
                "rename",
                sha,
                size,
                m.tmp,
                actor=user,
                guard=target.guard,
                client_mtime=m.mtime,
                tz=settings.timezone,
            )
            if top is None and len(m.parts) == 1:
                top = placed  # één bestand bovenaan, rechtstreeks in de gekozen map
        if top is None:
            top = folders[(members[0].parts[0],)]
        out = await one_out(session, user, top)
        return Response(out.model_dump_json(), status_code=201, media_type="application/json")
    finally:
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)


# --- Inpakken --------------------------------------------------------------------------------


class Pack(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=archive.MAX_IDS)
    name: str = Field(default="", max_length=255)
    format: Literal["zip", "7z", "tar", "tar.gz"] = "zip"


def free_space(path: Path) -> int:
    """Wat er na RESERVE nog vrij is op de schijf van path (0 als het minder is)."""
    try:
        return max(0, shutil.disk_usage(path).free - RESERVE)
    except OSError:
        return 0


def _size(e: archive.Entry) -> int:
    if e.source is None:
        return 0
    try:
        return e.source.stat().st_size
    except OSError:
        return 0


def _total(entries: list[archive.Entry]) -> int:
    return sum(_size(e) for e in entries)


def _stamp(moment: datetime) -> float:
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp()


def pack_into(entries: list[archive.Entry], target: Path, fmt: str) -> None:
    """Schrijft het archief naar target (in een thread). Een bestand dat op schijf ontbreekt,
    slaat hij over."""
    if fmt == "7z":
        # Zonder compressie als het meeste al gecomprimeerd is (foto's, video): veel sneller
        packed = sum(_size(e) for e in entries if PACKED.search(e.path))
        items = [
            libarchive.WriteItem(e.path, e.kind == "dir", e.source, _stamp(e.modified_at))
            for e in entries
        ]
        libarchive.write_7z(target, items, store=packed * 2 > _total(entries))
        return
    if fmt in ("tar", "tar.gz"):
        mode, opts = ("w:gz", {"compresslevel": 6}) if fmt == "tar.gz" else ("w", {})
        with tarfile.open(target, mode, **opts) as tf:
            for e in entries:
                info = tarfile.TarInfo(e.path)
                info.mtime = int(_stamp(e.modified_at))
                if e.kind == "dir":
                    info.type, info.mode = tarfile.DIRTYPE, 0o755
                    tf.addfile(info)
                    continue
                if e.source is None or not e.source.exists():
                    continue
                info.size, info.mode = e.source.stat().st_size, 0o644
                with open(e.source, "rb") as f:
                    tf.addfile(info, f)
        return
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for e in entries:
            info = zipfile.ZipInfo(
                e.path + ("/" if e.kind == "dir" else ""), archive._date_time(e.modified_at)
            )
            if e.kind == "dir":
                info.external_attr = (0o40755 << 16) | 0x10
                zf.writestr(info, b"")
                continue
            if e.source is None or not e.source.exists():
                continue
            info.external_attr = 0o644 << 16
            packed = PACKED.search(e.path)
            info.compress_type = zipfile.ZIP_STORED if packed else zipfile.ZIP_DEFLATED
            with open(e.source, "rb") as f, zf.open(info, "w", force_zip64=True) as out:
                while block := f.read(BLOCK):
                    out.write(block)


@router.post("/pack", status_code=201)
async def pack(
    body: Pack,
    user: CurrentUser,
    session: Session,
    blobs: Store,
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Bestanden en mappen inpakken als zip, 7z, tar of tar.gz, naast het eerste item."""
    tops = await archive.checked(session, user, body.ids)
    entries = await archive.entries_of(session, tops, blobs)
    total = await anyio.to_thread.run_sync(_total, entries)
    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    disk = await anyio.to_thread.run_sync(free_space, Path(blobs.tmp)) // 2
    if total > min(MAX_PACK, disk):
        raise _fail("archive_too_big")
    first = tops[0]
    target = await copy_target(session, user, first)
    if body.format == "7z" and not libarchive.available():
        raise errors.fail(422, "invalid_input", "Inpakken als 7z kan niet op deze server")
    ext = body.format
    base = archive.zip_name(body.name or (first.name if len(tops) == 1 else "archief"))
    for known in (".tar.gz", ".tar", ".7z"):
        if base.lower().endswith(known):
            base = base[: -len(known)].rstrip() or "archief"
            break
    await session.commit()

    SLOTS.check(user.id, "pack")
    await anyio.Path(blobs.tmp).mkdir(parents=True, exist_ok=True)
    work = Path(await anyio.to_thread.run_sync(lambda: tempfile.mkdtemp(dir=blobs.tmp)))
    try:
        path = work / f"out.{ext}"
        async with SLOTS.hold(user.id, "pack"):
            await anyio.to_thread.run_sync(pack_into, entries, path, body.format)
        sha, size = await _digest(path)
        placed = await place_file(
            session,
            blobs,
            target.owner,
            target.parent,
            f"{base}.{ext}",
            "rename",
            sha,
            size,
            path,
            actor=user,
            guard=target.guard,
            tz=settings.timezone,
        )
        out = await one_out(session, user, placed)
        return Response(out.model_dump_json(), status_code=201, media_type="application/json")
    finally:
        await anyio.to_thread.run_sync(shutil.rmtree, work, True)
