"""Disk usage (plugin `schijfgebruik`, docs/schijfgebruik.md): what takes up the space, like
QDirStat. Two sources:

- **files** (this module): the user's own tree in the platform. Grouped queries give the totals
  per folder; adding them up along the tree happens here, in memory;
- **server** (administrators, app/schijfscan.py): folders on the disk of this node, or a scan
  file of another machine, read once into a tree in memory.

The numbers are logical sizes for files (what counts towards the quota) and allocated blocks for
the server (what the disk really loses)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Node, Version
from app.schijfscan import SIZES
from app.text import fold

SHOWN = 200  # entries of one folder; the rest is added up
NESTED = 24  # entries inside an entry, for the map
AGES = ((30, "month"), (365, "year"), (730, "two_years"), (1825, "five_years"))
# Names that are usually left over: of the system (macOS, Windows), of an editor or of a download
# that was cut off. Compared with the folded name (text.fold), so capitals do not matter.
JUNK_NAMES = (".ds_store", "thumbs.db", "ehthumbs.db", "desktop.ini")
JUNK_LIKE = ("~$%", ".\\_%", "%.tmp", "%.temp", "%.bak", "%.part", "%.crdownload", "%.swp", "%~")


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
    changed: datetime | None = None  # the newest change of a file in it, also below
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
    for parent, ftype, size, count, changed in await session.execute(
        select(
            Node.parent_id,
            Node.ftype,
            func.sum(Node.size),
            func.count(),
            func.max(Node.modified_at),
        )
        .where(*mine(owner_id))
        .group_by(Node.parent_id, Node.ftype)
    ):
        if f := folders.get(parent):
            f.own_size += int(size)
            f.own_files += count
            f.types[ftype] += int(size)
            f.changed = newest(f.changed, changed)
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
            parent.changed = newest(parent.changed, f.changed)
            for ftype, size in f.types.items():
                parent.types[ftype] += size
    return folders


def newest(a: datetime | None, b: datetime | None) -> datetime | None:
    if a is None or b is None:
        return a or b
    return max(a, b)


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


def size_class(column: Any = Node.size) -> Any:
    """SQL: the size class of a file, as a place in SIZES (0: empty, 1: under 1 KiB, ...)."""
    return case(*((column < edge, i) for i, edge in enumerate(SIZES[1:])), else_=len(SIZES) - 1)


def junk() -> Any:
    """SQL: a file that is probably left over: empty, or with a name like .DS_Store, Thumbs.db,
    ~$report.docx, something.tmp or something.bak."""
    name = Node.search_name
    return or_(
        Node.size == 0,
        name.in_(JUNK_NAMES),
        *(name.like(pattern, escape="\\") for pattern in JUNK_LIKE),
    )


def named(text: str) -> Any:
    """SQL: the name has this text in it; * stands for any text and ? for one character."""
    folded = fold(text.strip())
    if "*" not in folded and "?" not in folded:
        return Node.search_name.contains(folded, autoescape=True)
    pattern = folded.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return Node.search_name.like(pattern.replace("*", "%").replace("?", "_"), escape="\\")
