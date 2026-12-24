"""Disk usage (plugin `schijfgebruik`, docs/schijfgebruik.md): what takes up the space, like
QDirStat. Two sources:

- **files**: the user's own tree in the platform. Two grouped queries give the totals per folder;
  adding them up along the tree happens here, in memory;
- **server** (administrators): folders on the disk of this node. Reading a disk takes long, so it
  runs in a thread, one at a time, and stops after SCAN_S (the answer then says so).

The numbers are logical sizes for files (what counts towards the quota) and allocated blocks for
the server (what the disk really loses)."""

from __future__ import annotations

import os
import stat
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import Node, Version

SCAN_S = 25.0
SHOWN = 200  # entries of one folder; the rest is added up
NESTED = 24  # entries inside an entry, for the map
AGES = ((30, "month"), (365, "year"), (730, "two_years"), (1825, "five_years"))


# --- your files ---------------------------------------------------------------------------------


@dataclass
class Folder:
    id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str
    size: int = 0  # of everything in it, also below
    files: int = 0
    versions: int = 0  # older versions of those files
    own_size: int = 0  # of the files directly in it
    own_files: int = 0
    types: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    children: list[Folder] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.size + self.versions

    @property
    def main_type(self) -> str:
        return max(self.types, key=lambda t: self.types[t]) if self.types else "other"


def mine(owner_id: uuid.UUID, kind: str = "file") -> list[Any]:
    """The user's own nodes, without the trash."""
    return [Node.owner_id == owner_id, Node.kind == kind, Node.dead == 0]


async def tree(session: AsyncSession, owner_id: uuid.UUID) -> dict[uuid.UUID, Folder]:
    rows = await session.execute(
        select(Node.id, Node.parent_id, Node.name).where(*mine(owner_id, "dir"))
    )
    folders = {i: Folder(i, parent, name) for i, parent, name in rows}
    for parent, ftype, size, count in await session.execute(
        select(Node.parent_id, Node.ftype, func.sum(Node.size), func.count())
        .where(*mine(owner_id))
        .group_by(Node.parent_id, Node.ftype)
    ):
        if f := folders.get(parent):
            f.own_size += int(size)
            f.own_files += count
            f.types[ftype] += int(size)
    for parent, size in await session.execute(
        select(Node.parent_id, func.sum(Version.size))
        .join(Version, Version.node_id == Node.id)
        .where(*mine(owner_id))
        .group_by(Node.parent_id)
    ):
        if f := folders.get(parent):
            f.versions = int(size)
    top = []
    for f in folders.values():
        f.size, f.files = f.own_size, f.own_files
        if (parent := folders.get(f.parent_id)) is not None:
            parent.children.append(f)
        else:
            top.append(f)
    # Parents before children; adding up then goes the other way round
    order: list[Folder] = []
    while top:
        f = top.pop()
        order.append(f)
        top.extend(f.children)
    for f in reversed(order):
        if (parent := folders.get(f.parent_id)) is not None:
            parent.size += f.size
            parent.files += f.files
            parent.versions += f.versions
            for ftype, size in f.types.items():
                parent.types[ftype] += size
    return folders


def path_of(folders: dict[uuid.UUID, Folder], folder_id: uuid.UUID | None) -> list[Folder]:
    """From the root to the folder itself."""
    found: list[Folder] = []
    f = folders.get(folder_id)
    while f is not None:
        found.append(f)
        f = folders.get(f.parent_id)
    return found[::-1]


def age(now: datetime, column: Any = Node.modified_at) -> Any:
    """SQL: how long ago a file was changed, as one of AGES or "older"."""
    return case(
        *((column >= now - timedelta(days=days), name) for days, name in AGES), else_="older"
    )


# --- the disk of this node ----------------------------------------------------------------------


class NotAllowed(Exception):
    pass


def roots(settings: Settings) -> dict[str, str]:
    """What an administrator may look into: the system disk, the data and the NAS folder. Only
    names and sizes are read, never what is in a file."""
    found = {"system": "/", "data": os.path.realpath(settings.data_dir)}
    if settings.nas_dir and os.path.isdir(settings.nas_dir):
        found["nas"] = os.path.realpath(settings.nas_dir)
    return found


@dataclass
class Entry:
    name: str
    kind: str  # dir | file | mount (another disk) | denied
    size: int = 0
    files: int = 0
    modified: float = 0.0
    children: list[Entry] = field(default_factory=list)

    def out(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "size": self.size,
            "files": self.files,
            "modified": self.modified,
            "children": [c.out() for c in biggest(self.children)[:NESTED]],
        }


def biggest(entries: list[Entry]) -> list[Entry]:
    return sorted(entries, key=lambda e: (-e.size, e.name))


class Scan:
    """One folder with everything below it, without following links or entering another disk."""

    def __init__(self, stop: Event, limit_s: float = SCAN_S) -> None:
        self.stop = stop
        self.until = time.monotonic() + limit_s
        self.complete = True
        self.seen: set[tuple[int, int]] = set()  # hard links count once

    def late(self) -> bool:
        if self.stop.is_set() or time.monotonic() > self.until:
            self.complete = False
        return not self.complete

    def _size(self, info: os.stat_result) -> int:
        if info.st_nlink > 1 and stat.S_ISREG(info.st_mode):
            key = (info.st_dev, info.st_ino)
            if key in self.seen:
                return 0
            self.seen.add(key)
        return info.st_blocks * 512

    def run(self, path: str) -> list[Entry]:
        """The entries of `path`, each with the total of everything in it."""
        device = os.lstat(path).st_dev
        found = []
        for name, full, info in self._list(path):
            entry = self._entry(name, info, device)
            if entry.kind == "dir":
                for sub, sub_path, sub_info in self._list(full, entry):
                    child = self._entry(sub, sub_info, device)
                    if child.kind == "dir":
                        self._below(sub_path, child, device)
                    entry.children.append(child)
                    entry.size += child.size
                    entry.files += child.files
                    entry.modified = max(entry.modified, child.modified)
            found.append(entry)
        return biggest(found)

    def _entry(self, name: str, info: os.stat_result, device: int) -> Entry:
        if stat.S_ISDIR(info.st_mode):
            kind = "dir" if info.st_dev == device else "mount"
            return Entry(name, kind, info.st_blocks * 512 if kind == "dir" else 0)
        return Entry(name, "file", self._size(info), 1, info.st_mtime)

    def _list(self, path: str, entry: Entry | None = None):
        try:
            with os.scandir(path) as found:
                for item in found:
                    if self.late():
                        return
                    try:
                        yield item.name, item.path, item.stat(follow_symlinks=False)
                    except OSError:
                        continue  # gone meanwhile
        except OSError:
            if entry is not None:
                entry.kind = "denied"

    def _below(self, path: str, into: Entry, device: int) -> None:
        todo = [path]
        first = True
        while todo and not self.late():
            for name, full, info in self._list(todo.pop(), into if first else None):
                entry = self._entry(name, info, device)
                into.size += entry.size
                into.files += entry.files
                into.modified = max(into.modified, entry.modified)
                if entry.kind == "dir":
                    todo.append(full)
            first = False


def inside(settings: Settings, root: str, path: str) -> tuple[str, str]:
    """(the root, the folder) as real paths; NotAllowed when it lies outside the root."""
    base = roots(settings).get(root)
    if base is None:
        raise NotAllowed
    full = os.path.realpath(os.path.join(base, path.lstrip("/")))
    if not Path(full).is_relative_to(base) or not os.path.isdir(full):
        raise NotAllowed
    return base, full


def scan(path: str, stop: Event, limit_s: float = SCAN_S) -> tuple[list[Entry], bool]:
    run = Scan(stop, limit_s)
    return run.run(path), run.complete
