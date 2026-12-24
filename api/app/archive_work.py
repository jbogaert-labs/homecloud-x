"""Reading an archive, in a process of its own (app/apart.py): an archive comes from outside, and
libarchive and the decompressors are native code. This module only knows the archive, the folder
to write to and the limit; the names from the archive never reach the disk.

`unpack` returns the members; `run` is the version for apart (an answer in JSON). See
app/routers/archive_tools.py for what may be unpacked and what is left out.

An archive with a password: zip goes through libarchive, 7z and rar through the program `unar`
(libarchive cannot decrypt those). unar does write names from the archive to the disk, so it gets
its own folder, only the entries with a safe name, never a link, and this module gives every file
its number afterwards. Without the program such an archive stays archive_password."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import time
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app import apart, libarchive
from app.text import CONTROL

FORBIDDEN = re.compile(r"[/\\]")  # as in routers/files.py
MAX_NAME = 255
MAX_MEMBERS = 10_000
BLOCK = 1024 * 1024
# De eerste bytes van wat libarchive leest (7z, rar 1.5-4, rar 5, zstd); de rest leest Python zelf
MAGIC = (b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07", b"\x28\xb5\x2f\xfd")
# 20 GB of slow compression takes a while; without an end it would hold a place for ever
CPU_S = 3600
WALL_S = 2 * 3600
MEMORY_MB = 2048


class Fail(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class Member:
    parts: tuple[str, ...]  # het pad in het archief, schoon, per stuk
    is_dir: bool
    tmp: Path | None  # het uitgepakte bestand (eigen naam), None voor een map
    mtime: datetime | None


def safe_parts(name: str) -> tuple[str, ...] | None:
    """Het pad uit het archief als nette namen, of None als het niet mag (".." of leeg)."""
    raw = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if not raw or ".." in raw:
        return None
    out = []
    for part in raw:
        clean = CONTROL.sub("", FORBIDDEN.sub("_", part)).strip()[:MAX_NAME].strip()
        if not clean or clean in (".", ".."):
            return None
        out.append(clean)
    return tuple(out)


def _copy(source, target: Path, budget: list[int], limit: int) -> None:
    """Kopieert hooguit wat er nog in budget past; daarboven Fail archive_too_big."""
    with open(target, "wb") as out:
        while block := source.read(BLOCK):
            budget[0] += len(block)
            if budget[0] > limit:
                raise Fail("archive_too_big")
            out.write(block)


def _when(stamp: float | tuple | None) -> datetime | None:
    try:
        if isinstance(stamp, tuple):
            return datetime(*stamp, tzinfo=UTC)
        if stamp:
            return datetime.fromtimestamp(stamp, UTC)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def unpack(path: Path, out: Path, limit: int, passwords: list[str] | None = None) -> list[Member]:
    """Pakt het archief uit naar out (bestanden 0, 1, 2, ...). Fail met
    archive_unreadable, archive_too_many, archive_too_big, of archive_password (er is een
    wachtwoord nodig, of geen van passwords past)."""
    try:
        return _unpack(path, out, limit)
    except Fail as e:
        locked = e.code == "archive_password" or (
            e.code == "archive_unreadable" and _locked_rar(path)
        )
        if not locked:
            raise
        if not passwords:
            raise Fail("archive_password") from None
    _empty(out)
    if zipfile.is_zipfile(path):
        return _unpack(path, out, limit, passwords)
    if shutil.which("unar") is None or shutil.which("lsar") is None:
        raise Fail("archive_unreadable")
    for word in passwords:
        try:
            return _unar(path, out, limit, word)
        except Fail as e:
            if e.code != "archive_password":
                raise
            _empty(out)
    raise Fail("archive_password")


def _locked_rar(path: Path) -> bool:
    """libarchive does not see that the files in a rar 5 are encrypted: it calls them damaged."""
    with open(path, "rb") as f:
        if f.read(4) != b"Rar!" or shutil.which("lsar") is None:
            return False
    listed = subprocess.run(  # noqa: S603, S607 - no shell, and the path is ours
        ["lsar", "-json", str(path)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
    )  # fmt: skip
    try:
        return any(e.get("XADIsEncrypted") for e in json.loads(listed.stdout)["lsarContents"])
    except (ValueError, KeyError):
        return False


def _empty(folder: Path) -> None:
    for x in folder.iterdir():
        shutil.rmtree(x) if x.is_dir() and not x.is_symlink() else x.unlink()


def _size(folder: Path) -> int:
    total = 0
    for base, _, names in os.walk(folder):
        for n in names:
            try:
                total += os.lstat(os.path.join(base, n)).st_size
            except OSError:
                pass  # just renamed
    return total


def _unar(path: Path, out: Path, limit: int, password: str) -> list[Member]:
    """A 7z or rar with this password. Fail archive_password when it does not fit: unar cannot
    always tell a wrong password from a damaged archive, and with a password the first is likely."""
    quiet = {"stdin": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    listed = subprocess.run(  # noqa: S603, S607 - no shell, and the path is ours
        ["lsar", "-json", "-p", password, str(path)], stdout=subprocess.PIPE, check=False, **quiet
    )
    try:
        entries = json.loads(listed.stdout)["lsarContents"]
    except (ValueError, KeyError):
        entries = []
    if listed.returncode != 0 or not entries:
        raise Fail("archive_password")
    if len(entries) > MAX_MEMBERS:
        raise Fail("archive_too_many")
    wanted = [
        str(int(e["XADIndex"]))
        for e in entries
        if safe_parts(str(e.get("XADFileName", "")))
        and not any("link" in k.lower() or "device" in k.lower() for k in e)
    ]
    if sum(int(e.get("XADFileSize") or 0) for e in entries) > limit:
        raise Fail("archive_too_big")
    if not wanted:
        return []
    folder = out / "unar"
    folder.mkdir()
    proc = subprocess.Popen(  # noqa: S603, S607
        ["unar", "-q", "-D", "-r", "-nr", "-k", "skip", "-p", password, "-o", str(folder),
         "-i", str(path), *wanted],
        stdout=subprocess.DEVNULL, **quiet,
    )  # fmt: skip
    pause = 0.02
    while proc.poll() is None:
        time.sleep(pause)
        pause = min(pause * 2, 1.0)
        if _size(folder) > limit:
            proc.kill()
            proc.wait()
            raise Fail("archive_too_big")
    if proc.returncode != 0:
        raise Fail("archive_password")
    members: list[Member] = []
    for base, folders, names in os.walk(folder):
        for name in sorted(folders) + sorted(names):
            found = Path(base) / name
            info = found.lstat()
            parts = safe_parts(found.relative_to(folder).as_posix())
            if parts is None:
                continue
            if stat.S_ISDIR(info.st_mode):
                members.append(Member(parts, True, None, _when(info.st_mtime)))
            elif stat.S_ISREG(info.st_mode):
                tmp = out / str(len(members))
                members.append(Member(parts, False, tmp, _when(info.st_mtime)))
                found.replace(tmp)
    if _size(out) > limit:
        raise Fail("archive_too_big")
    shutil.rmtree(folder)
    return members


def _unpack(path: Path, out: Path, limit: int, passwords: list[str] | None = None) -> list[Member]:
    members: list[Member] = []
    budget = [0]

    def add(name: str, is_dir: bool, read, mtime) -> None:
        if len(members) >= MAX_MEMBERS:
            raise Fail("archive_too_many")
        parts = safe_parts(name)
        if parts is None:
            return
        if is_dir:
            members.append(Member(parts, True, None, _when(mtime)))
            return
        tmp = out / str(len(members))
        with read() as source:
            _copy(source, tmp, budget, limit)
        members.append(Member(parts, False, tmp, _when(mtime)))

    try:
        with open(path, "rb") as f:
            head = f.read(8)
        if head.startswith(MAGIC):

            def entry(e: libarchive.Entry, data) -> None:
                if e.is_dir or e.is_file:  # een link of iets anders: niet uitpakken
                    add(e.name, e.is_dir, lambda: data, e.mtime)

            libarchive.read(path, entry)
        elif passwords:

            def locked(e: libarchive.Entry, data) -> None:
                if e.is_dir or e.is_file:
                    add(e.name, e.is_dir, lambda: data, e.mtime)

            libarchive.read(path, locked, zip_too=True, passwords=passwords)
        elif zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as zf:
                if any(info.flag_bits & 1 for info in zf.infolist()):
                    raise Fail("archive_password")
                for info in zf.infolist():
                    kind = stat.S_IFMT(info.external_attr >> 16)
                    if kind and kind not in (stat.S_IFREG, stat.S_IFDIR):
                        continue  # een link of iets anders: niet uitpakken
                    add(info.filename, info.is_dir(), lambda i=info: zf.open(i), info.date_time)
        else:
            # Als stroom (r|*): een tar.gz wordt zo één keer gelezen, van voor naar achter
            with tarfile.open(path, "r|*") as tf:
                for info in tf:
                    if info.isdir():
                        add(info.name, True, None, info.mtime)
                    elif info.isfile():
                        add(info.name, False, lambda i=info: tf.extractfile(i), info.mtime)
    except Fail:
        raise
    except libarchive.Encrypted:
        raise Fail("archive_password") from None
    except (
        zipfile.BadZipFile,
        tarfile.TarError,
        libarchive.ArchiveError,
        EOFError,
        OSError,
        ValueError,
        RuntimeError,
    ):
        raise Fail("archive_unreadable") from None
    return members


def run(path: Path, out: Path, limit: int, passwords: list[str]) -> list[list]:
    """unpack for apart.call: every member as [parts, is_dir, name of the file in out, mtime]."""
    return [
        [m.parts, m.is_dir, m.tmp.name if m.tmp else None, m.mtime.timestamp() if m.mtime else None]
        for m in unpack(path, out, limit, passwords)
    ]


async def unpack_apart(
    path: Path, out: Path, limit: int, passwords: list[str] | None = None
) -> list[Member]:
    """The members of the archive, unpacked in out by a separate process. Fail as in unpack; out
    of time or memory, or a process that stopped: archive_unreadable."""
    try:
        found = await apart.call(
            "app.archive_work:run",
            path,
            out,
            limit,
            passwords or [],
            cpu_s=CPU_S,
            wall_s=WALL_S,
            memory_mb=MEMORY_MB,
        )
    except apart.Refused as e:
        raise Fail(e.code) from None
    except apart.Failed:
        raise Fail("archive_unreadable") from None
    members = []
    for parts, is_dir, tmp, mtime in found:
        clean = safe_parts("/".join(parts))  # the answer is checked again on this side
        if clean is None or (tmp is None) != is_dir or (tmp is not None and not tmp.isdigit()):
            raise Fail("archive_unreadable")
        target = out / tmp if tmp is not None else None
        if target is not None and (target.is_symlink() or not target.is_file()):
            raise Fail("archive_unreadable")
        members.append(Member(clean, is_dir, target, _when(mtime)))
    return members
